"""Non-clicking checks after the static measurement. Timing-sensitive findings need review."""
import re

from playwright.sync_api import Error

from fidelity import close

TARGETS = """() => {
 const result=[], seen=new Set();
 for(const e of document.querySelectorAll('a[href],button,[role=button],[role=menuitem],summary')){
   const r=e.getBoundingClientRect(), x=r.x+r.width/2,y=r.y+r.height/2;
   if(r.width<8||r.height<8||!e.contains(document.elementFromPoint(x,y)))continue;
   const name=(e.getAttribute('aria-label')||e.innerText||e.title||e.localName).trim().slice(0,60);
   if(seen.has(name))continue;
   seen.add(name);
   result.push({name,x,y});
   if(result.length===6)break;
 }
 return result;
}"""

STATE = """({x,y})=>{
 const e=document.elementFromPoint(x,y)?.closest('a[href],button,[role=button],[role=menuitem],summary');
 if(!e)return null;
 const data={};
 for(const [i,n] of [e,...e.querySelectorAll('*')].slice(0,8).entries()){
   const s=getComputedStyle(n);
   for(const k of ['color','backgroundColor','borderBottomColor','opacity','transform',
    'textDecorationLine','boxShadow','fill','stroke','visibility','display','transitionDuration',
    'transitionTimingFunction','transitionProperty','animationName','animationDuration'])
     data[i+'.'+k]=s[k];
   data[i+'.expanded']=n.getAttribute('aria-expanded');
 }
 return data;
}"""


def hover(page, tick):
    results = {}
    page.mouse.move(-1, -1)
    tick(80)
    for target in page.evaluate(TARGETS):
        before = page.evaluate(STATE, target)
        page.mouse.move(target["x"], target["y"])
        tick(350)
        after = page.evaluate(STATE, target)
        page.mouse.move(-1, -1)
        tick(160)
        # Save only properties changed from the resting state.
        results[target["name"]] = (
            {k: v for k, v in after.items() if before.get(k) != v}
            if before and after else None
        )
    return results


def probe(page, tick):
    try:
        return {"hover": hover(page, tick)}
    except Error as exc:
        return {"hover": {}, "error": str(exc)[:150]}


def equivalent(key, x, y):
    prop = key.split(".")[-1]
    if close(x, y, prop):
        return True
    if not isinstance(x, str) or not isinstance(y, str):
        return False
    if prop == "opacity":
        return abs(float(x) - float(y)) <= 0.010001
    pattern = r"rgba?\((\d+), (\d+), (\d+)(?:, ([.\d]+))?\)"
    a, b = re.fullmatch(pattern, x), re.fullmatch(pattern, y)
    return bool(a and b and all(abs(int(a[i])-int(b[i])) <= 2 for i in (1,2,3))
                and abs(float(a[4] or 1)-float(b[4] or 1)) <= 0.010001)


def hover_findings(a, b):
    findings = []
    for side in (a, b):
        if side.get("error"):
            findings.append("hover probe incomplete")
    for name in sorted(a["hover"].keys() | b["hover"].keys()):
        x, y = a["hover"].get(name), b["hover"].get(name)
        if x is None or y is None:
            findings.append(f"hover target unavailable: {name}")
        elif x != y:
            props = sorted(k for k in x.keys() | y.keys() if k not in x or k not in y or not equivalent(k, x[k], y[k]))
            if not props:
                continue
            findings.append(f"hover differs: {name} ({', '.join(props[:6])})")
    return findings


def extend(report, live, replay, missing=()):
    report["design_verdict"] = report["verdict"]
    a, b = live["behavior"], replay["behavior"]
    findings = hover_findings(a, b)
    counts = {"rates": 0, "canvases": 0}
    for path, node in live["nodes"].items():
        other = replay["nodes"].get(path, {})
        for key in ("rates", "canvases"):
            x, y = node.get(key), other.get(key)
            if x is None and y is None:
                continue
            counts[key] += 1
            if key == "rates" and x != y:
                findings.append(f"playback rate differs: {path}")
            if key == "canvases":
                if not x or not y:
                    findings.append(f"canvas samples incomplete: {path}")
                elif max(abs(i-j) for i,j in zip(x,y)) > 45:
                    findings.append(f"canvas average color or coverage differs: {path}")
    findings.extend("offline dependency missing: " + s for s in sorted(set(missing)))
    report["behavior"] = {"live": a, "offline": b, "checked": counts, "findings": findings}
