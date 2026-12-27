"""Integration tests with real Chromium. No external websites or inference calls."""
import json
import os
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from interactive import capture, read, replay

HTML = """<!doctype html><meta charset="utf-8"><title>Field notes</title>
<link rel=stylesheet href=/style.css>
<header><b>✳ &nbsp; Field notes</b><span>Project journal &nbsp; / &nbsp; June</span></header>
<main><small>WEEKLY BRIEF &nbsp; / &nbsp; 24</small><h1>Ask about the project</h1>
<form><input aria-label="Message" id=prompt placeholder="Ask a question…" autocomplete=off>
<button id=send>Send ↑</button></form>
<article hidden id=answer><small>PROJECT ASSISTANT</small><p id=reply></p></article>
</main><aside id=notice>Feedback</aside>
<script>
document.querySelector('form').onsubmit=async e=>{
 e.preventDefault();
 const res=await fetch('/answer',{method:'POST',body:document.querySelector('#prompt').value});
 const data=await res.json();
 document.querySelector('#answer').hidden=false;
 document.querySelector('#reply').textContent=data.reply;
};
</script>"""
CSS = """*{box-sizing:border-box}body{background:#f6f5ee;color:#153f35;margin:0;font:18px Arial}
header{display:flex;justify-content:space-between;align-items:center;padding:29px 5%;border-bottom:1px solid #d5dad3}
header span{font-size:15px}header b{font-size:24px;letter-spacing:-1px}
main{width:760px;margin:145px auto}h1{font:56px Georgia;letter-spacing:-2px;margin:20px 0 34px}
small{font:600 12px monospace;letter-spacing:1.8px;color:#577061}
form{display:flex;border-radius:20px;background:white;padding:13px;border:1px solid #d4ddd4;box-shadow:0 6px 22px #143c3010}
input{flex:1;font:20px Arial;border:none;padding:0 18px;outline:none}
button,aside{background:#145343;color:white;padding:15px 25px;border:0;border-radius:12px;font:18px Arial}
button:hover{background:#27705d}aside{position:fixed;bottom:22px;right:26px;font-size:14px}
article{background:#e2ebdf;border-radius:20px;margin-top:24px;padding:31px}
p{font:22px/1.5 Georgia;margin:13px 0 0}
"""
PROMPT = "What did we ship?"
REPLY = "We launched the shared calendar and added a weekly summary for every team."
NEW = "What should we show in the demo?"
CUSTOM = "Start with the new timeline. Drag a milestone to Friday and show how the whole team’s schedule updates."
FLOW = [{"action":"move","x":405,"y":390,"steps":6},
        {"action":"type","selector":"#prompt","value":PROMPT,"delay_ms":18},
        {"action":"hover","selector":"#send"},
        {"action":"click","selector":"#send"},
        {"action":"visible","selector":"#reply"}]


@contextmanager
def site():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, body, mime):
            data = body.encode()
            self.send_response(200)
            self.send_header("Content-Type",mime+"; charset=utf-8")
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Set-Cookie","demo=private")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location","/long")
                self.end_headers()
            elif self.path == "/long":
                self.send('<style>body{height:2500px}</style><h1>Scroll demo</h1>',"text/html")
            elif self.path == "/style.css":
                self.send(CSS,"text/css")
            elif self.path == "/next":
                self.send('<a id="link" href="/">Home</a>',"text/html")
            else:
                self.send(HTML,"text/html")

        def do_POST(self):
            body = self.rfile.read(int(self.headers['content-length'])).decode()
            self.send(json.dumps({"reply":REPLY if body==PROMPT else body}),"application/json")

    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()


class Interactive(unittest.TestCase):
    def setUp(self):
        if os.getenv("INTERACTIVE_DEMO"):
            self.root = Path(os.environ["INTERACTIVE_DEMO"])
        else:
            tmp = tempfile.TemporaryDirectory()
            self.addCleanup(tmp.cleanup)
            self.root = Path(tmp.name)

    def test_api_edit(self):
        archive = self.root/"chat"
        with site() as url:
            capture(url, archive, FLOW)
        # From here onwards the HTTP listener is closed.
        rows = read(archive/"archive.json")["responses"]
        self.assertTrue(all("set-cookie" not in row["headers"] for row in rows))
        rid = str(next(row["id"] for row in rows if row["method"]=="POST"))

        def check(p):
            self.assertEqual(p.locator("#reply").inner_text(), REPLY)
            self.assertTrue(p.locator("#notice").is_visible())
            self.assertEqual(p.locator("#send").evaluate("e=>getComputedStyle(e).backgroundColor"),"rgb(39, 112, 93)")
        result = replay(archive,self.root/"original",inspect=check)
        self.assertEqual(result["misses"],[])
        edits = {"elements":{"h1":{"text":"Plan the next walkthrough"},
                             "#send":{"style":{"background-color":"#4338ca"}},
                             "#notice":{"hide":True}},
                 "responses":{rid:{"match_any_body":True,"json":{"reply":CUSTOM}}}}
        actions = [dict(s) for s in FLOW]
        actions[1].update(value=NEW,delay_ms=24)

        def check_edit(p):
            self.assertEqual(p.locator("#reply").inner_text(),CUSTOM)
            self.assertEqual(p.locator("#prompt").input_value(),NEW)
            self.assertFalse(p.locator("#notice").is_visible())
            self.assertEqual(p.locator("h1").inner_text(),"Plan the next walkthrough")
            self.assertEqual(p.locator("#send").evaluate("e=>getComputedStyle(e).backgroundColor"),"rgb(67, 56, 202)")
            p.evaluate("document.querySelector('h1').textContent='changed by app'")
            p.wait_for_function("document.querySelector('h1').textContent==='Plan the next walkthrough'")
        result = replay(archive,self.root/"edited",edits=edits,actions=actions,speed=2,inspect=check_edit)
        self.assertEqual(result["misses"],[])
        self.assertEqual(result["unmatched"],[])
        for name,obj in (("alternative",actions),("overrides",edits)):
            (self.root/(name+".json")).write_text(json.dumps(obj,indent=2))

    def test_callback(self):
        def actions(p):
            p.locator("#prompt").press_sequentially(PROMPT,delay=15)
            p.locator("#send").click()
            p.locator("#reply").wait_for()
        with site() as url:
            capture(url,self.root/"callback",actions)
        res=replay(self.root/"callback",self.root/"callback-out",
                   inspect=lambda p:self.assertEqual(p.locator("#reply").inner_text(),REPLY))
        self.assertFalse(res["misses"])

    def test_empty_and_miss(self):
        with site() as url:
            capture(url,self.root/"base")
        self.assertEqual(read(self.root/"base/actions.json"),[])
        def check(p):
            self.assertTrue(p.locator("#answer").is_hidden())
            self.assertTrue(p.evaluate("fetch('/uncaptured').then(()=>false,()=>true)"))
        res=replay(self.root/"base",self.root/"base-out",inspect=check)
        self.assertEqual(res["misses"],[["GET",url+"uncaptured","fetch"]])

    def test_navigation(self):
        def flow(p):
            p.locator("#link").click()
            p.locator("#prompt").fill(PROMPT)
            p.locator("#prompt").press("Enter")
            p.locator("#reply").wait_for()
        with site() as url:
            capture(url+"next",self.root/"navigation",flow)
        res=replay(self.root/"navigation",self.root/"nav-out",
                   inspect=lambda p:self.assertEqual(p.locator("#reply").inner_text(),REPLY))
        self.assertFalse(res["misses"])

    def test_redirect_scroll_video(self):
        steps = [{"action":"scroll","y":740},{"action":"wait","ms":300}]
        with site() as url:
            capture(url+"start",self.root/"long",steps)
        out = self.root/"long-out"
        res = replay(self.root/"long",out,video=True,component="h1",
                     inspect=lambda p:self.assertEqual(p.evaluate("scrollY"),740))
        self.assertFalse(res["misses"])
        self.assertGreater((out/"replay.webm").stat().st_size,500)
        self.assertIn("Scroll demo",(out/"component/component.html").read_text())


if __name__ == "__main__":
    unittest.main()
