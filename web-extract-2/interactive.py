"""Editable single-tab Playwright captures. Only use trusted, public, non-sensitive pages.

    capture("example.org", "demo")
    capture(url, "flow", lambda page: page.locator("#menu").click())
    replay("flow", "preview", edits={"elements": {"h1": {"text": "Updated"}}})

The browser runs the original application. Treat the archive as private executable
content. No login sessions are imported. See INTERACTIVE.md for the file format.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as BrowserError, sync_playwright

VIEW = {"width": 1440, "height": 900}
STRIP = {"content-encoding", "content-length", "transfer-encoding", "set-cookie",
         "connection", "alt-svc", "report-to", "nel", "set-cookie2", "refresh-token"}


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def digest(body):
    return hashlib.sha256(body).hexdigest()


def new_folder(folder):
    root = Path(folder)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    return root


@contextmanager
def browser(view, offline, headed, video_dir=None):
    with sync_playwright() as pw:
        proxy = "http://127.0.0.1:1" if offline else os.getenv("HTTPS_PROXY")
        b = pw.chromium.launch(headless=not headed, proxy={"server": proxy} if proxy else None,
                               executable_path=os.getenv("CHROMIUM") or shutil.which("chromium"),
                               args=["--disable-background-networking"])
        try:
            options = {}
            if video_dir:
                options.update(record_video_dir=video_dir, record_video_size=view)
            ctx = b.new_context(viewport=view, offline=offline, service_workers="block",
                                locale="en-US", timezone_id="UTC", **options)
            try:
                if offline:
                    ctx.route_web_socket("**/*", lambda ws: ws.close())
                yield ctx
            finally:
                ctx.close()
        finally:
            b.close()


def identity(req):
    return dict(method=req.method, url=req.url, range=req.headers.get("range", ""),
                body_hash=digest(req.post_data_buffer or b""))


class Recorder:
    """Save decoded responses incrementally. Index repeated requests in start order."""
    def __init__(self, ctx, root, report):
        self.assets = root / "assets"
        self.assets.mkdir()
        self.report = report
        self.entries = []
        self.pending = {}
        # Routing disables browser cache so bodies are available for replay.
        ctx.route("**/*", lambda route: route.continue_())
        ctx.on("request", self.start)
        ctx.on("requestfinished", self.finish)
        ctx.on("requestfailed", self.failed)

    def start(self, req):
        row = dict(id=len(self.entries), type=req.resource_type, **identity(req))
        self.entries.append(row)
        self.pending[req] = row

    def failed(self, req):
        self.pending.pop(req, None)
        self.report["failed"].append([req.url, req.failure])

    def finish(self, req):
        row = self.pending.get(req)
        if row is None:
            return
        try:
            res = req.response()
            if res is None:
                raise ValueError("No response")
            headers = {k: v for k, v in res.all_headers().items() if k.lower() not in STRIP}
            empty = req.method == "HEAD" or res.status in (204, 205, 301, 302, 303, 304, 307, 308)
            body = b"" if empty else res.body()
            name = digest(body)
            path = self.assets / name
            if not path.exists():
                path.write_bytes(body)
            row.update(blob=name, status=res.status, headers=headers, bytes=len(body))
            if res.status >= 400:
                self.report["failed"].append([req.url, res.status])
        except (BrowserError, ValueError) as exc:
            self.report["errors"].append([req.url, str(exc)[:240]])
        finally:
            self.pending.pop(req, None)


class Playback:
    def __init__(self, folder, archive, edits, report):
        self.folder, self.report = folder, report
        self.rows = defaultdict(list)
        self.counts = Counter()
        self.overrides = edits.get("responses", {})
        self.match = {}
        known = set()
        for row in archive["responses"]:
            rid = str(row["id"])
            known.add(rid)
            change = self.overrides.get(rid, {})
            if change.get("match_any_body"):
                # Explicit per-endpoint opt-in for a retyped prompt.
                key = (row["method"], row["url"], row["range"])
                if key in self.match:
                    raise ValueError("Only one body fallback per endpoint")
                self.match[key] = row
            self.rows[self.key(row)].append(row)
        if set(self.overrides) - known:
            raise ValueError("Unknown response ID")

    @staticmethod
    def key(row):
        return tuple(row[k] for k in ("method", "url", "range", "body_hash"))

    def __call__(self, route):
        req = route.request
        key = self.key(identity(req))
        options = self.rows.get(key)
        if options:
            n = self.counts[key]
            row = options[min(n, len(options)-1)]
            self.counts[key] += 1
        else:
            row = self.match.get(key[:3])
        if row is None:
            self.report["misses"].append([req.method, req.url, req.resource_type])
            return route.abort("internetdisconnected")
        rid = str(row["id"])
        change = self.overrides.get(rid, {})
        headers = row["headers"].copy()
        try:
            if "json" in change:
                body = json.dumps(change["json"]).encode()
                headers["content-type"] = "application/json"
            elif "text" in change:
                body = change["text"].encode()
            elif "file" in change:
                body = Path(change["file"]).read_bytes()
            else:
                name = row["blob"]
                if not re.fullmatch("[0-9a-f]{64}", name):
                    raise ValueError("Invalid asset name")
                body = (self.folder / "assets" / name).read_bytes()
                if digest(body) != name:
                    raise ValueError("Corrupt asset")
            if "content_type" in change:
                headers["content-type"] = change["content_type"]
            route.fulfill(status=row["status"], headers=headers, body=body)
            self.report["served"].append(row["id"])
        except (OSError, ValueError, BrowserError) as exc:
            self.report["errors"].append([rid, str(exc)[:240]])
            route.abort("failed")


# Native browser events cover ordinary Playwright callbacks. Explicit JSON steps
# preserve higher-level operations such as waits, navigation and drag paths.
SELECTOR = r"""
function selector(el) {
  const parts=[];
  while(el && el.nodeType===1) {
    if(el.id && document.querySelectorAll('#'+CSS.escape(el.id)).length===1) {
      parts.unshift('#'+CSS.escape(el.id)); break;
    }
    let i=1;
    for(let n=el.previousElementSibling;n;n=n.previousElementSibling)
      if(n.localName===el.localName)i++;
    parts.unshift(CSS.escape(el.localName)+':nth-of-type('+i+')');
    el=el.parentElement;
  }
  return parts.join(' > ');
}
"""
RECORD = """(() => {
""" + SELECTOR + r"""
if (window!==top) return;
let active=true, lastMove=0;
window.__weStart=()=>active=true;
window.__weStop=()=>active=false;
function emit(data) {
  if(active) window.__weLog({...data, at:Math.round(performance.timeOrigin+performance.now())});
}
function secret(t) {
  return t.matches('input[type=password],input[type=file],[autocomplete*=password],[autocomplete^="cc-"],[autocomplete="one-time-code"]');
}
function listen(type, fn) {
  addEventListener(type,e=>{if(active && e.isTrusted && e.target instanceof Element)fn(e,e.target)},true);
}
listen('click',(e,t)=>{
  if(!secret(t) && e.detail) emit({action:'click',selector:selector(t)});
});
listen('input',(e,t)=>{
  if(secret(t)) return emit({action:'redacted'});
  if(t.matches('select'))return emit({action:'select',selector:selector(t),value:t.value});
  if(t.matches('input[type=checkbox],input[type=radio]'))return;
  if(t.matches('input,textarea')||t.isContentEditable)
    emit({action:'fill',selector:selector(t),value:t.isContentEditable?t.innerText:t.value});
});
listen('keydown',(e,t)=>{
  if(!secret(t) && ['Enter','Tab','Escape','ArrowDown','ArrowUp','ArrowLeft','ArrowRight'].includes(e.key))
    emit({action:'key',key:e.key});
});
listen('mousemove',e=>{
  if(performance.now()-lastMove>35 || !lastMove){
    lastMove=performance.now(); emit({action:'move',x:e.clientX,y:e.clientY});
  }
});
addEventListener('scroll',e=>{
  if(!active)return;
  const t=e.target;
  if(t===document)emit({action:'scroll',x:scrollX,y:scrollY});
  else if(t instanceof Element)emit({action:'scroll',selector:selector(t),x:t.scrollLeft,y:t.scrollTop});
},true);
})();"""

CURSOR = r"""(() => {
  if(top!==window)return;
  const dot=document.createElement('we-pointer');
  dot.style.cssText='position:fixed;z-index:2147483647;pointer-events:none;width:14px;height:14px;border:2px solid white;border-radius:50%;background:#151525;box-shadow:0 1px 5px #0006;transition:scale .12s';
  addEventListener('mousemove',e=>{
    if(!dot.isConnected)document.documentElement.append(dot);
    dot.style.left=e.clientX-9+'px';dot.style.top=e.clientY-9+'px';
  },true);
  addEventListener('mousedown',()=>dot.style.scale='1.5',true);
  addEventListener('mouseup',()=>setTimeout(()=>dot.style.scale='1',130),true);
})();"""

# Apply changes to the live DOM in replay only. Keep edits across SPA rerenders.
PATCH = r"""(rules=>{
  const seen=new Set(), errors=new Set();
  window.__weEdits={seen,errors};
  function apply(){
    for(const [sel,p] of Object.entries(rules)){
      let els;
      try{els=document.querySelectorAll(sel)}catch(e){errors.add(sel);continue}
      for(const el of els){
        seen.add(sel);
        if ('text' in p && el.textContent!==p.text)el.textContent=p.text;
        if ('src' in p && el.getAttribute('src')!==p.src){
          el.removeAttribute('srcset'); el.setAttribute('src',p.src);
        }
        const styles={...p.style};
        if(p.hide) styles.display='none';
        for(const [k,v] of Object.entries(styles)){
          if(el.style.getPropertyValue(k)!==v || el.style.getPropertyPriority(k)!=='important')
            el.style.setProperty(k,v,'important');
        }
      }
    }
  }
  let pending=false;
  new MutationObserver(()=>{
    if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;apply()})}
  }).observe(document,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['class','id','src']});
  addEventListener('DOMContentLoaded',apply);
  apply();
})"""

INVENTORY = """() => {
""" + SELECTOR + r"""
const props=['color','backgroundColor','backgroundImage','fontFamily','fontSize','fontWeight',
'lineHeight','letterSpacing','borderRadius','boxShadow','padding','gap','display','position','animationName','transitionDuration'];
const nodes=[];
for(const el of document.body.querySelectorAll('*')){
  const r=el.getBoundingClientRect();
  if(!r.width||!r.height)continue;
  const s=getComputedStyle(el);
  if(s.visibility==='hidden')continue;
  nodes.push({selector:selector(el),tag:el.localName,role:el.getAttribute('role'),
    text:[...el.childNodes].filter(n=>n.nodeType===3).map(n=>n.data.trim()).join(' ').slice(0,250),
    src:el.currentSrc||el.getAttribute('src'),box:[r.x+scrollX,r.y+scrollY,r.width,r.height],
    style:Object.fromEntries(props.map(k=>[k,s[k]]))});
}
return {url:location.href,title:document.title,nodes};
}"""


def step(page, s, speed=1):
    a = s["action"]
    if s.get("before_ms"):
        page.wait_for_timeout(s["before_ms"]/speed)
    loc = page.locator(s["selector"]) if s.get("selector") else None
    if a == "click":
        loc.click()
    elif a == "hover":
        loc.hover()
    elif a == "fill":
        loc.fill(s["value"])
    elif a == "type":
        loc.fill("")
        loc.press_sequentially(s["value"], delay=s.get("delay_ms", 50)/speed)
    elif a == "select":
        loc.select_option(s["value"])
    elif a == "press":
        loc.press(s["key"])
    elif a == "key":
        page.keyboard.press(s["key"])
    elif a == "move":
        page.mouse.move(s["x"], s["y"], steps=max(1, round(s.get("steps", 1)/speed)))
    elif a in ("down", "up"):
        getattr(page.mouse, a)()
    elif a == "scroll":
        xy = [s.get("x", 0), s["y"]]
        if loc is not None:
            loc.evaluate("(e,[x,y])=>e.scrollTo({left:x,top:y,behavior:'instant'})", xy)
        else:
            page.evaluate("([x,y])=>scrollTo({left:x,top:y,behavior:'instant'})", xy)
    elif a == "wait":
        page.wait_for_timeout(s["ms"]/speed)
    elif a == "visible":
        loc.wait_for(state="visible")
    elif a == "goto":
        page.goto(s["url"], wait_until="domcontentloaded")
    else:
        raise ValueError(f"Unsupported action {a!r}. Replace redacted steps before replay.")


def callback_steps(page, run, events):
    events.clear()
    start = page.evaluate("()=>{window.__weStart();return Date.now()}")
    run(page)
    page.wait_for_timeout(100)
    end = page.evaluate("()=>{window.__weStop();return Date.now()}")
    steps = []
    for event in events:
        at = event.pop("at")
        event["before_ms"] = max(0, at-start)
        start = at
        steps.append(event)
    if end > start:
        steps.append({"action": "wait", "ms": end-start})
    # Turn successive one-character insertions into a single editable prompt.
    result = []
    for s in steps:
        prev = result[-1] if result else {}
        if (s["action"] == "fill" and prev.get("action") in ("type", "fill")
                and prev["selector"] == s["selector"] and s["before_ms"] < 1000
                and len(s["value"]) == len(prev["value"])+1
                and s["value"].startswith(prev["value"])
                and (prev["action"] == "type" or len(prev["value"]) == 1)):
            n = len(prev["value"])
            prev.update(action="type", value=s["value"],
                        delay_ms=round((prev.get("delay_ms", 0)*(n-1)+s["before_ms"])/n))
        else:
            result.append(s)
    return result


def settle(page, report):
    # Wait for visible images only. Lazy images farther down remain untouched.
    page.wait_for_timeout(300)
    missing = page.evaluate("""async()=>{
      const visible=()=>[...document.images].filter(el=>{
        const r=el.getBoundingClientRect();
        return r.top<innerHeight && r.bottom>0 && r.left<innerWidth && r.right>0
          && r.width>4 && r.height>4 && !el.naturalWidth;
      });
      const until=performance.now()+2400;
      while(performance.now()<until && (visible().length||document.fonts.status==='loading'))
        await new Promise(resolve=>setTimeout(resolve,100));
      return visible().map(el=>el.currentSrc||el.src||el.alt||'(no source)');
    }""")
    if missing:
        report["unloaded"].append({"url": page.url, "images": missing})


def scan(page, report):
    for i in range(1, 51):
        end = page.evaluate("""i=>{
          scrollTo({top:i*innerHeight*.8,behavior:'instant'});
          return scrollY+innerHeight>=document.documentElement.scrollHeight-1;
        }""", i)
        settle(page, report)
        if end and page.evaluate("scrollY+innerHeight>=document.documentElement.scrollHeight-1"):
            break
    else:
        report["errors"].append("Scroll limit reached")
    page.evaluate("scrollTo({top:0,behavior:'instant'})")
    settle(page, report)


def snapshot(page, root, name):
    page.screenshot(path=root / (name+".png"))
    write(root / (name+".json"), page.evaluate(INVENTORY))


def export_component(page, selector, folder):
    """Inspect an isolated selection. Its markup still depends on the original runtime."""
    root = new_folder(folder)
    loc = page.locator(selector)
    loc.screenshot(path=root/"preview.png")
    markup = loc.evaluate("""el=>{
      const copy=el.cloneNode(true);
      const originals=[el,...el.querySelectorAll('*')];
      [copy,...copy.querySelectorAll('*')].forEach((n,i)=>{
        const source=originals[i];
        if(n.matches('input')){
          if(['password','file','hidden'].includes(n.type)) n.removeAttribute('value');
          else n.setAttribute('value',source.value);
          if(n.type==='checkbox'||n.type==='radio')n.toggleAttribute('checked',source.checked);
        }
        if(n.matches('textarea'))n.textContent=source.value;
        if(n.matches('option'))n.toggleAttribute('selected',source.selected);
      });
      return copy.outerHTML;
    }""")
    (root/"component.html").write_text(markup, encoding="utf8")
    data = loc.evaluate("""el=>{const style=getComputedStyle(el);
        return {rect:el.getBoundingClientRect().toJSON(),
                styles:Object.fromEntries([...style].map(k=>[k,style.getPropertyValue(k)]))}}""")
    write(root/"component.json", dict(selector=selector, **data))


def new_report():
    return dict(errors=[], failed=[], unloaded=[], misses=[], served=[], sockets=[])


def open_page(ctx, url, report):
    page = ctx.new_page()
    page.set_default_timeout(10000)
    page.on("pageerror", lambda exc: report["errors"].append(str(exc)[:240]))
    page.on("websocket", lambda ws: report["sockets"].append(ws.url))
    res = page.goto(url, wait_until="domcontentloaded", timeout=90000)
    if not res or res.status >= 400:
        raise ValueError(f"Navigation failed: {res.status if res else url}")
    report["document_url"] = res.url
    settle(page, report)
    return page


def capture(url, folder, actions=None, *, scroll=None, view=None, headed=False):
    """actions can be a list of steps, a synchronous callback(page), or None."""
    url = url if "://" in url else "https://" + url
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
        raise ValueError("Expected HTTP(S) URL without embedded credentials")
    root = new_folder(folder)
    view = view or VIEW
    scroll = not actions if scroll is None else scroll
    report = new_report()
    events = []
    with browser(view, False, headed) as ctx:
        rec = Recorder(ctx, root, report)
        if callable(actions):
            ctx.expose_binding("__weLog", lambda source, event: events.append(event))
            ctx.add_init_script(RECORD)
        page = open_page(ctx, url, report)
        landing = page.url
        if scroll:
            scan(page, report)
        snapshot(page, root, "base")
        if callable(actions):
            steps = callback_steps(page, actions, events)
        else:
            steps = list(actions or [])
            for item in steps:
                step(page, item)
        if steps:
            settle(page, report)
            snapshot(page, root, "final")
        # Drain pending requests for a bounded time. Long-lived connections are reported.
        for _ in range(20):
            page.wait_for_timeout(100)
            if not rec.pending:
                break
        report["pending"] = [r.url for r in rec.pending]
        rows = [r for r in rec.entries if "blob" in r]
        if not any(r["type"] == "document" and 200 <= r["status"] < 300 for r in rows):
            raise RuntimeError("No replayable document captured")
        # Chromium won't re-intercept the follow-up to a fulfilled HTTP redirect.
        # Navigate to the recorded response URL directly, preserving the fragment.
        entry = report["document_url"]
        if urlsplit(landing).fragment:
            entry += "#" + urlsplit(landing).fragment
        archive = dict(version=1, url=url, landing=landing, entry=entry, view=view, scroll=scroll,
                       final_url=page.url, responses=rows)
        write(root/"actions.json", steps)
        write(root/"edits.json", dict(elements={}, responses={}))
        write(root/"capture.json", report)
        write(root/"archive.json", archive)
    return dict(folder=str(root), responses=len(rows), actions=len(steps), **report)


def replay(folder, output, *, edits=None, actions=None, speed=1, inspect=None,
           headed=False, keep_open=False, video=False, cursor=False, component=None):
    """Run in a fresh offline browser. inspect(page) can assert or drive the final UI."""
    if speed <= 0:
        raise ValueError("speed must be positive")
    folder = Path(folder)
    archive = read(folder/"archive.json")
    if archive["version"] != 1:
        raise ValueError("Unsupported archive version")
    if edits is None:
        edits = read(folder/"edits.json")
    if actions is None:
        actions = read(folder/"actions.json")
    out = new_folder(output)
    report = new_report()
    rules = edits.get("elements", {})
    try:
        with browser(archive["view"], True, headed or keep_open, out if video else None) as ctx:
            ctx.route("**/*", Playback(folder, archive, edits, report))
            if cursor:
                ctx.add_init_script(CURSOR)
            if rules:
                ctx.add_init_script("("+PATCH+")("+json.dumps(rules)+")")
            page = open_page(ctx, archive.get("entry", archive["landing"]), report)
            recording = page.video.path() if video else None
            if archive["scroll"]:
                scan(page, report)
            snapshot(page, out, "base")
            for i, item in enumerate(actions):
                report["step"] = i
                step(page, item, speed)
            if actions:
                settle(page, report)
                snapshot(page, out, "final")
            if rules:
                seen, invalid = page.evaluate("()=>[[...__weEdits.seen],[...__weEdits.errors]]")
                report["unmatched"] = sorted(set(rules)-set(seen))
                report["invalid"] = invalid
            if inspect:
                inspect(page)
            if component:
                export_component(page, component, out/"component")
            if keep_open:
                while not page.is_closed():
                    try:
                        page.wait_for_timeout(250)
                    except BrowserError:
                        if not page.is_closed():
                            raise
        if recording:
            Path(recording).rename(out/"replay.webm")
        report["completed"] = True
    except Exception as exc:
        report["completed"] = False
        report["errors"].append(str(exc)[:400])
        raise
    finally:
        write(out/"replay.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("capture")
    live.add_argument("url")
    live.add_argument("folder")
    live.add_argument("--scroll", action=argparse.BooleanOptionalAction, default=None)
    offline = commands.add_parser("replay")
    offline.add_argument("folder")
    offline.add_argument("output")
    offline.add_argument("--edits", type=read)
    offline.add_argument("--speed", type=float, default=1)
    offline.add_argument("--video", action="store_true")
    offline.add_argument("--cursor", action="store_true")
    offline.add_argument("--component", help="Export the final element matching a CSS selector")
    offline.add_argument("--open", action="store_true", dest="keep_open")
    for cmd in (live, offline):
        cmd.add_argument("--actions", type=read)
        cmd.add_argument("--headed", action="store_true")
    args = vars(parser.parse_args())
    result = (capture if args.pop("command") == "capture" else replay)(**args)
    print(json.dumps({k:len(v) if isinstance(v,list) else v for k,v in result.items()}, indent=2))


if __name__ == "__main__":
    main()
