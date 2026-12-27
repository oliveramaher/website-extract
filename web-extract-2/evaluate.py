"""Record public responses or replay a recorded flow in a new, disconnected Chromium."""

import argparse
import hashlib
import json
import os
import shutil
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

import fidelity
import behavior

view = {"width": 1440, "height": 900}


def key(req):
    return " ".join(
        [
            req.method,
            req.url,
            req.headers.get("range", ""),
            hashlib.sha256(req.post_data_buffer or b"").hexdigest()
            if req.method == "POST"
            else "",
        ]
    ).strip()


def render(pw, url, live, store, profile, preview):
    mode = "live" if live else "offline"
    data = store["index"]
    blobs = store["bodies"]
    log = {"errors": [], "failed": [], "miss": [], "served": [], "checks": {}}
    proxy = os.getenv("HTTPS_PROXY") if live else "http://127.0.0.1:1"
    browser = pw.chromium.launch(
        headless=True,
        executable_path=os.getenv("CHROMIUM") or shutil.which("chromium"),
        proxy={"server": proxy} if proxy else None,
        args=["--enable-unsafe-swiftshader", "--disable-background-networking"],
    )
    ctx = browser.new_context(
        service_workers="block",
        viewport=view,
        locale="en-US",
        timezone_id="UTC",
        offline=not live,
    )

    # Chromium exposes decoded response bodies. Strip wire encoding and cookies.
    def record(req):
        if req.resource_type == "media" and key(req) in data:
            return
        res = req.response()
        if not res:
            return
        headers = {
            k: v
            for k, v in res.all_headers().items()
            if k
            not in (
                "content-encoding",
                "content-length",
                "transfer-encoding",
                "set-cookie",
                "connection",
                "alt-svc",
                "report-to",
                "nel",
            )
        }
        try:
            body = b"" if res.status in [204, 301, 302, 303, 307, 308] else res.body()
            if not body and key(req) in data and data[key(req)]["status"] == 200:
                return
            name = hashlib.sha256(body).hexdigest()
            blobs[name] = body
            data[key(req)] = {
                "status": res.status,
                "headers": headers,
                "blob": name,
                "type": req.resource_type,
            }
        except (PlaywrightError, OSError) as e:
            log["errors"].append(str(e)[:200] + req.url[:120])

    durations = store["durations"]
    starts = {}

    def started(req):
        if req.resource_type == "font" and "fonts" in profile:
            starts[req] = time.monotonic()

    def finished(req):
        if req in starts:
            durations[req.url] = round(time.monotonic() - starts.pop(req), 3)

    if live:
        ctx.on("request", started)
        ctx.on("requestfinished", finished)

    log["dependencies"] = []
    def route(r):
        req = r.request
        if live:
            if (
                "video" in profile
                and req.resource_type == "media"
                and req.method == "GET"
                and req.url.endswith(".mp4")
            ):
                res = r.fetch(timeout=45000)
                body = res.body()
                name = hashlib.sha256(body).hexdigest()
                blobs[name] = body
                data[key(req)] = {
                    "headers": {
                        k: v
                        for k, v in res.headers.items()
                        if k
                        in (
                            "content-type",
                            "content-range",
                            "accept-ranges",
                            "access-control-allow-origin",
                        )
                    },
                    "status": res.status,
                    "blob": name,
                    "type": "media",
                }
                return r.fulfill(response=res)
            if (
                "prefetch" in profile
                and req.resource_type == "other"
                and req.url.split("?")[0].endswith((".js", ".css"))
            ):
                return r.abort("blockedbyclient")
            return r.continue_()
        k = key(req)
        if k not in data:
            log["miss"].append(k)
            if "behavior" in profile and req.resource_type in ("script","stylesheet","font"):
                log["dependencies"].append(req.resource_type+" "+req.url.split("?")[0][:160])
            return r.abort("internetdisconnected")
        item = data[k]
        if req.resource_type == "font" and "fonts" in profile:
            time.sleep(min(1, durations.get(req.url, 0)))
        payload = blobs[item["blob"]]
        log["served"].append(k)
        r.fulfill(
            status=item["status"],
            headers=item["headers"],
            body=payload,
        )

    ctx.route("**/*", route)
    ctx.route_web_socket("**/*", lambda ws: ws.close())
    if live:
        ctx.on("requestfinished", record)
    ctx.on("requestfailed", lambda r: log["failed"].append([r.url[:180], r.failure]))
    if (
        not live
        and store.get("country")
        and urlsplit(url).hostname == "www.wikipedia.org"
    ):
        ctx.add_cookies(
            [{"url": url, "name": "GeoIP", "value": store["country"] + ":"}]
        )
    page = ctx.new_page()
    page.on("pageerror", lambda e: log["errors"].append(str(e)[:240]))
    page.set_default_timeout(10000)

    pending = set()

    def track(req):
        if req.resource_type in ("font", "stylesheet", "image", "script"):
            pending.add(req)

    ctx.on("request", track)
    ctx.on("requestfinished", lambda r: pending.discard(r))
    ctx.on("requestfailed", lambda r: pending.discard(r))

    def settle():
        quiet = 0
        for _ in range(15 if "wall" in profile else 45):
            page.wait_for_timeout(150)
            quiet = 0 if pending else quiet + 1
            if quiet >= 3:
                break
        log["pending"] = [r.url for r in pending]

        if "wall" in profile:
            return
        page.evaluate("""() => Promise.race([document.fonts.ready.then(()=>true),
          new Promise(resolve=>window.__realTimer(()=>resolve(false),3000))])""")

    start = store["time"]
    page.add_init_script("""window.__realTimer=window.setTimeout.bind(window);
    {let state=12345;Math.random=()=>((state=Math.imul(1664525,state)+1013904223>>>0)/4294967296)}""")
    if "video" in profile:
        # Keep autoplay from racing the screenshot after seek.
        page.add_init_script("""{
          const play=HTMLMediaElement.prototype.play;
          HTMLMediaElement.prototype.play=function(){
            return this.dataset.previewLocked ? Promise.resolve() : play.call(this)
          }
        }""")
    if "wall" not in profile:
        page.clock.install(time=start - 60)
        page.clock.pause_at(start)
    # Wall mode leaves time and animation callbacks native.
    try:
        resp = page.goto(
            url if live else store["landing"],
            wait_until="domcontentloaded",
            timeout=int(os.getenv("NAVIGATION_TIMEOUT_MS", "60000")),
        )
        if live:
            store["landing"] = page.url
        if resp.status >= 400:
            raise ValueError(f"HTTP {resp.status}")

        if "navigation" in profile:
            page.wait_for_timeout(3200)
            page.wait_for_load_state("load", timeout=30000)
            if page.title() == "Client Challenge":
                raise ValueError("Landing page did not finish loading")
            if live:
                store["landing"] = page.url
        if "hydrate" in profile or "frames" in profile:
            settle()

        page.evaluate(fidelity.PROBE, {"selectors": [], "scrollOnly": True, "extra": "behavior" in profile})
        for ms in (500, 1000, 1500):
            if "wall" in profile:
                page.wait_for_timeout(ms)
            elif "fast" in profile:
                page.clock.fast_forward(ms)
            elif "frames" in profile:
                for step in range(ms // 100):
                    page.clock.run_for(100)
                    page.wait_for_timeout(35)
            else:
                page.clock.run_for(ms)
            settle()
            page.evaluate("()=>window.__sampleMotion()")
        if "finish" in profile:
            page.evaluate("""() => {
              for(const a of document.getAnimations()){
                if(Number.isFinite(a.effect.getComputedTiming().endTime)){
                  try {a.finish()} catch {}
                }else if(typeof a.currentTime==='number'){ a.pause();a.currentTime=3000 }
              }
            }""")
            settle()
        # Retry failed visible images once. Do not retry forms or analytics.
        log["retried"] = page.evaluate("""() => {
          const retry=[...document.images].filter(i=>{
            const r=i.getBoundingClientRect();
            return i.complete && !i.naturalWidth && /^https?:/.test(i.currentSrc)
                && r.bottom>0 && r.top<innerHeight && r.width>0;
          });
          for (const i of retry) i.src=i.currentSrc;
          return retry.length;
        }""")
        if log["retried"]:
            settle()
        page.evaluate("""()=>{
          for(const a of document.getAnimations()){
            if(a.playState==='running' && typeof a.currentTime==='number'){a.pause();a.currentTime=3000}
          }
          for(const v of document.querySelectorAll('video')){
            v.pause();if(v.readyState && Number.isFinite(v.duration))v.currentTime=Math.min(3,v.duration/2)
          }
        }""")
        settle()

        if "video" in profile:
            page.evaluate("""async () => {
              for(const v of document.querySelectorAll('video')){
                if(!v.getBoundingClientRect().width) continue;
                v.dataset.previewLocked='1';v.pause();
                const wait=event=>Promise.race([new Promise(ok=>v.addEventListener(event,ok,{once:true})),new Promise(ok=>window.__realTimer(ok,3500))]);
                if(!v.readyState) await wait("loadedmetadata");
                if(Number.isFinite(v.duration)){
                  const done=wait("seeked");v.currentTime=Math.min(3,v.duration/2);await done;
                }
              }
            }""")
            page.wait_for_timeout(350)

        if live and urlsplit(url).hostname == "www.wikipedia.org":
            store["country"] = page.evaluate(
                """() => document.cookie.match(/GeoIP=([A-Z]{2}):/)?.[1]"""
            )
        if preview:
            log["scroll"] = [page.evaluate("scrollY")]
            page.screenshot(path=preview / f"{mode}-top.png", timeout=30000)

        def tick(ms):
            if "wall" not in profile:
                page.clock.run_for(ms)
            page.wait_for_timeout(ms)

        if os.getenv("FULL_SCROLL", "1") == "1":
            page.evaluate("()=>{window.__sampleMotion();window.__sampleCanvas()}")
            at_end = False
            for i in range(1, 51):
                at_end = page.evaluate(
                    "(i)=>{scrollTo(0,i*innerHeight*.8);return scrollY+innerHeight>=document.documentElement.scrollHeight-2}",
                    i,
                )
                page.evaluate("()=>window.__sampleMotion()")
                tick(130)
                page.evaluate("()=>{window.__sampleMotion();window.__sampleCanvas()}")
                tick(120)
                page.evaluate("()=>{window.__sampleMotion();window.__sampleCanvas()}")
                if preview:
                    log["scroll"].append(page.evaluate("scrollY"))
                    page.screenshot(path=preview / f"{mode}-{i:02}.png", timeout=30000)
                if at_end:
                    break
            page.evaluate("scrollTo(0,0)")
            tick(400)
            settle()
        design = fidelity.measure(
            page,
            advance=tick, extra="behavior" in profile,
            selectors=json.loads(os.getenv("POPUP_SELECTORS", "[]")),
            archive=data if live else {k: data[k] for k in log["served"]},
        )
        if os.getenv("FULL_SCROLL", "1") == "1" and not at_end:
            design["warnings"].append("Scroll scan did not reach end of document")
        if "behavior" in profile:
            design["behavior"] = behavior.probe(page, tick)
        return design, log
    finally:
        browser.close()


def evaluate(target, *, include_design=False, preview=None, options="hydrate,video,behavior"):
    """Return the verdict and optional live design. Site data lives only for this call."""
    url = target if "://" in target else "https://" + target
    parts = urlsplit(url)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username
        or parts.password
    ):
        raise ValueError("Expected a public HTTP(S) URL without credentials")
    if preview is not None:
        preview = Path(preview)
        preview.mkdir(parents=True, exist_ok=False)
    store = {"time": int(time.time()), "index": {}, "bodies": {}, "durations": {}}
    profile = set(options.split(","))
    with sync_playwright() as pw:
        try:
            original, a = render(pw, url, True, store, profile, preview)
            replay, b = render(pw, url, False, store, profile, preview)
            result = fidelity.compare(original, replay)
            result["design_verdict"] = result["verdict"]
            if "behavior" in profile:
                behavior.extend(result, original, replay, b["dependencies"])
            result["network"] = {
                "recorded": len(store["index"]),
                "served": len(b["served"]),
                "misses": len(b["miss"]),
                "errors": [len(a["errors"]), len(b["errors"])],
            }
            if preview:
                result["scroll"] = [a["scroll"], b["scroll"]]
            if include_design:
                result["live_design"] = original
            return result
        finally:
            for name in ("index", "bodies", "durations"):
                store[name].clear()
            store.clear()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Compare one public page with its offline replay in memory."
    )
    parser.add_argument("url")
    parser.add_argument(
        "--design", action="store_true", help="Include live design data in stdout"
    )
    parser.add_argument("--preview", type=Path, help="Opt in to PNGs in a new folder")
    parser.add_argument("--options", default="hydrate,video,behavior")
    args = parser.parse_args()
    report = evaluate(
        args.url, include_design=args.design, preview=args.preview, options=args.options
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit({"PASS": 0, "FAIL": 1, "REVIEW": 2}[report["verdict"]])
