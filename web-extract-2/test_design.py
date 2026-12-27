"""Run offline. VIDEO_FIXTURE can point at any local silent Chromium-compatible MP4."""

import os
import shutil
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

import behavior
from fidelity import PROBE, compare, measure

PAGE = """<!doctype html><style>
body{margin:0;font-family:Arial,sans-serif;color:#162035}
main{padding:40px} h1{font:700 42px/1.2 Arial;margin:0}
button{background:#234595;color:white;border:none;border-radius:24px;padding:10px 18px}
#spot{background:#f50;width:50px;height:50px;animation:drift 4s infinite linear paused}
@keyframes drift{to{transform:translateX(200px)}}
footer{margin-top:1400px}
</style>
<main><h1>First light</h1><button>Read the guide</button><div id=spot></div>
<img alt=mark height=32 width=32 src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='32' height='32'%3E%3Crect width='32' height='32' fill='blue'/%3E%3C/svg%3E">
<footer>Made for readers</footer></main>"""


class DesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(
            executable_path=os.getenv("CHROMIUM") or shutil.which("chromium"),
            proxy={"server": "http://127.0.0.1:1"},
        )
        cls.page = cls.browser.new_page(offline=True, service_workers="block")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def snap(self, action="", ticks=None, *, extra=False):
        self.page.set_content(PAGE)
        if action:
            self.page.evaluate("()=>{" + action + "}")
        return measure(self.page, advance=ticks or (lambda ms: None), extra=extra)

    def check(self, a, b, verdict, group=None):
        result = compare(a, b)
        self.assertEqual(
            result["verdict"],
            verdict,
            (result["warnings"][:2], result["differences"][:2]),
        )
        if group:
            self.assertIn(group, result["categories"])

    def test_equivalent(self):
        ref = self.snap()
        for case in [
            "",
            "document.getAnimations()[0].currentTime=2800",
            """document.body.insertAdjacentHTML('afterbegin','<dialog open>Newsletter</dialog>')""",
            """document.body.insertAdjacentHTML('beforeend','<div class="cookie-banner" style="position:fixed;bottom:0">Consent</div>')""",
            "document.querySelector('button').style.background='#244696'",
            "document.querySelector('main').style.transform='translateX(2px)'",
        ]:
            with self.subTest(case=case):
                self.check(ref, self.snap(case), "PASS")

    def test_regressions(self):
        ref = self.snap()
        for selector, code, group in [
            ("h1", "style.fontFamily='monospace'", "renderedFonts"),
            ("h1", "style.fontWeight='400'", "typography"),
            ("h1", "textContent='Last light'", "text"),
            ("button", "style.borderRadius='21px'", "border"),
            ("button", "style.backgroundColor='#834595'", "paint"),
            ("button", "style.transform='translateX(8px)'", "rect"),
            ("main", "style.padding='56px'", "layout"),
            ("#spot", "style.animationDuration='8s'", "animations"),
            ("#spot", "remove()", "structure"),
            ("footer", "style.color='red'", "typography"),
            ("img", "src=this.src.replace('blue','red')", "media"),
            (
                "button",
                "insertAdjacentHTML('afterend','<aside>New section</aside>')",
                "structure",
            ),
        ]:
            with self.subTest(selector=selector, code=code):
                target = "document.querySelector('" + selector + "')"
                self.check(
                    ref,
                    self.snap(target + "." + code.replace("this.src", target + ".src")),
                    "FAIL",
                    group,
                )

    def test_margin_requires_identical_subtree(self):
        from copy import deepcopy
        a = self.snap()
        b = deepcopy(a)
        parent = next(k for k,n in a["nodes"].items() if n["tag"] == "main")
        child = next(k for k,n in a["nodes"].items() if n["tag"] == "button")
        b["nodes"][parent]["layout"]["marginLeft"] = "80px"
        self.check(a, b, "PASS")
        self.assertEqual(len(compare(a,b)["diagnostics"]), 1)
        b["nodes"][child]["rect"][0] += 12
        self.check(a, b, "FAIL", "rect")
        self.check(a, b, "FAIL", "layout")
        del b["nodes"][child]
        self.check(a, b, "FAIL", "structure")

    def test_small_paint_deltas(self):
        from copy import deepcopy
        a = self.snap()
        k = next(k for k,n in a["nodes"].items() if n["tag"] == "button")
        for group, prop, start, tiny, large in [
            ("paint","opacity","0.649051","0.651733","0.75"),
            ("vector","strokeWidth","1.93186px","1.93303px","2px"),
        ]:
            a["nodes"][k].setdefault(group,{})[prop] = start
            b = deepcopy(a)
            b["nodes"][k][group][prop] = tiny
            self.check(a, b, "PASS")
            b["nodes"][k][group][prop] = large
            self.check(a, b, "FAIL", group)
        a["nodes"][k]["paint"]["opacity"] = "0"
        b = deepcopy(a)
        b["nodes"][k]["paint"]["opacity"] = "0.001"
        self.check(a, b, "FAIL", "paint")

    def test_missing_hash_is_inconclusive(self):
        from copy import deepcopy
        a = self.snap()
        k = next(k for k,n in a["nodes"].items() if n["tag"] == "img")
        b = deepcopy(a)
        a["nodes"][k]["media"]["hashes"] = ["original"]
        self.check(a, b, "REVIEW")
        b["nodes"][k]["media"]["loaded"] = False
        self.check(a, b, "FAIL", "media")
        b["nodes"][k]["media"].update(loaded=True, hashes=["different"])
        self.check(a, b, "FAIL", "media")

    def test_modal_and_regression(self):
        with_modal = self.snap("""document.body.insertAdjacentHTML('afterbegin','<div role="dialog">Sign up</div>');
          document.querySelector('button').style.borderRadius='0px'""")
        self.check(self.snap(), with_modal, "FAIL", "border")

    def test_js_motion(self):
        def move(ms):
            self.page.evaluate(
                "()=>{let m=document.querySelector('button');m.style.transform='translateX('+(++window.phase*8)+'px)'}"
            )

        first = self.snap("window.phase=1", move)
        self.check(first, self.snap("window.phase=5", move), "PASS")
        self.check(
            first,
            self.snap(
                "window.phase=5;document.querySelector('button').style.marginLeft='16px'",
                move,
            ),
            "FAIL",
            "rect",
        )

    def test_motion_before_final_measurement(self):
        def sample(offset, opacity, moving=True, shift=0):
            self.page.set_content(PAGE)
            self.page.evaluate("""() => {
                const b=document.querySelector('button');
                b.style.transform='translateY(2px)';
                b.style.opacity='0.5';
            }""")
            self.page.evaluate(PROBE, {"selectors": [], "scrollOnly": True})
            self.page.evaluate("""([y,o,moving,shift])=>{
                const b=document.querySelector('button');
                b.style.transform='translateY('+y+'px)';
                b.style.opacity=o;
                b.style.marginLeft=shift+'px';
                if(moving)window.__sampleMotion();
            }""", [offset, opacity, moving, shift])
            return measure(self.page, advance=lambda ms: None)

        first = sample(10, 0.7)
        self.check(first, sample(35, 0.9), "PASS")
        self.check(first, sample(35, 0.9, shift=18), "FAIL", "rect")
        self.check(first, sample(35, 0.9, False), "FAIL", "paint")

    def test_poster_only(self):
        def measure_poster(digest):
            self.page.set_content(
                PAGE
                + '<video src="https://fixture.invalid/demo.mp4" preload="none" poster="https://fixture.invalid/poster.png"></video>'
            )
            return measure(
                self.page,
                advance=lambda ms: None,
                archive={
                    "GET https://fixture.invalid/poster.png": {
                        "status": 200,
                        "blob": digest,
                    }
                },
            )

        first = measure_poster("aaa")
        self.assertEqual(len(first["posterOnly"]), 1)
        self.check(first, measure_poster("aaa"), "PASS")
        self.check(first, measure_poster("bbb"), "FAIL", "media")

    def test_not_a_popup(self):
        self.check(
            self.snap(),
            self.snap(
                "document.body.insertAdjacentHTML('afterbegin','<nav style=position:fixed>Menu</nav>')"
            ),
            "FAIL",
            "structure",
        )

    def test_unknown(self):
        page = self.snap("document.body.innerHTML=''")
        self.check(page, page, "REVIEW")

    def test_frame_sampling(self):
        init = """document.body.insertAdjacentHTML('beforeend','<canvas width=36 height=36></canvas>');
        window.count=0;window.paint=()=>{const c=document.querySelector('canvas').getContext('2d');
          c.fillStyle='rgb('+(++window.count*25)+',10,10)';c.fillRect(0,0,36,36)};
        window.paint()"""
        draw = lambda ms: self.page.evaluate("window.paint()")
        a = self.snap(init, draw)
        self.check(a, self.snap(init + ";window.paint()", draw), "PASS")
        self.check(a, self.snap(init), "FAIL", "canvas")
        self.check(self.snap(init), a, "REVIEW")

    def extended(self, a, b, missing=()):
        for doc in (a, b):
            doc.setdefault("behavior", {"hover": {}})
        result = compare(a, b)
        behavior.extend(result, a, b, missing)
        return result

    def test_generated_fonts(self):
        from copy import deepcopy
        a = self.snap()
        key = next(k for k,n in a["nodes"].items() if n["tag"] == "h1")
        b = deepcopy(a)
        a["nodes"][key]["renderedFonts"] = ["font0000000030ddda34_Text"]
        b["nodes"][key]["renderedFonts"] = ["font0000000030ddda45_Text"]
        self.check(a, b, "REVIEW")
        a["fontFiles"] = b["fontFiles"] = ["same"]
        self.check(a, b, "PASS")
        b["fontFiles"] = ["other"]
        self.check(a, b, "REVIEW")
        b["nodes"][key]["renderedFonts"] = ["font0000000030ddda45_Bold"]
        self.check(a, b, "FAIL", "renderedFonts")

    def test_motion_sample_is_not_layout(self):
        from copy import deepcopy
        a = self.snap()
        self.assertTrue(any("rates" in n for n in a["nodes"].values()))
        b = deepcopy(a)
        key = next(k for k,n in b["nodes"].items() if n["tag"] == "button")
        b["nodes"][key]["jsTransform"] = True
        self.check(a, b, "PASS")
        b["nodes"][key]["rect"][1] += 20
        self.check(a, b, "FAIL", "rect")

    def test_variable_fade_between_scroll_samples(self):
        def tile(values, color="#0fbf3e"):
            self.page.set_content(PAGE)
            self.page.evaluate("""color=>{
                const b=document.querySelector('button');
                b.style.opacity='var(--opacity)';
                b.style.backgroundColor=color;
            }""",color)
            self.page.evaluate(PROBE, {"selectors": [], "scrollOnly": True})
            for value in values:
                self.page.evaluate("v=>document.querySelector('button').style.setProperty('--opacity',v)", value)
            return measure(self.page, advance=lambda ms: None)
        first = tile([0.38,0.54])
        self.check(first, tile([0.58,0.87]), "PASS")
        self.check(first, tile([0.58,0.87,0]), "PASS")
        self.check(first, tile([0.87]), "FAIL", "paint")
        self.check(first, tile([0.58,0.87], "red"), "FAIL", "paint")

    def test_matching_coverage_notes(self):
        a,b = self.snap(), self.snap()
        a["warnings"] = ["x shadow tree", "y canvas not inspectable"]
        self.check(a,b,"REVIEW")
        b["warnings"] = list(a["warnings"])
        self.check(a,b,"PASS")
        self.assertEqual(len(compare(a,b)["coverage_notes"]), 2)
        a["warnings"].append("missing media not loaded")
        self.check(a,b,"REVIEW")

    def test_one_sided_transform_uses_original_geometry(self):
        def sample(start, end):
            self.page.set_content(PAGE)
            change = "v=>document.querySelector('main').style.transform='translateY('+v+'px)'"
            self.page.evaluate(change, start)
            self.page.evaluate(PROBE, {"selectors": [], "scrollOnly": True})
            self.page.evaluate(change, end)
            self.page.evaluate("window.__sampleMotion()")
            return measure(self.page, advance=lambda ms: None)
        moving = sample(10, 25)
        self.check(moving, sample(25, 25), "PASS")
        self.check(moving, sample(40, 40), "FAIL", "rect")

    def test_hover_regression(self):
        def sample(css):
            self.page.mouse.move(-1, -1)
            doc = self.snap(css)
            doc["behavior"] = behavior.probe(self.page, self.page.wait_for_timeout)
            return doc

        css = """document.head.insertAdjacentHTML('beforeend',
            '<style>button:hover{background:red}</style>')"""
        a = sample(css)
        self.assertEqual(self.extended(a, sample(css))["verdict"], "PASS")
        result = self.extended(a, sample(""))
        self.assertEqual(result["design_verdict"], "PASS")
        self.assertEqual(result["verdict"], "PASS")
        self.assertIn("backgroundColor", result["behavior"]["findings"][0])

    def test_hover_tolerance(self):
        def icon(alpha):
            return {"hover": {"Search": {"2.fill": f"rgba(34, 53, 71, {alpha})"}}}
        self.assertFalse(behavior.hover_findings(icon(0.98), icon(0.984)))
        self.assertTrue(behavior.hover_findings(icon(0.98), icon(0.5)))

    def test_playback_rate(self):
        a = self.snap(extra=True)
        b = self.snap("document.getAnimations()[0].playbackRate = 2", extra=True)
        result = self.extended(a, b)
        self.assertEqual(result["design_verdict"], "FAIL")
        self.assertEqual(result["verdict"], "FAIL")
        self.assertIn("rate", result["behavior"]["findings"][0])

    def test_canvas_color(self):
        def sample(color):
            init = """document.body.insertAdjacentHTML('beforeend','<canvas></canvas>');
            window.x=0;window.draw=()=>{
              const c=document.querySelector('canvas').getContext('2d');
              c.fillStyle='COLOR';c.fillRect(0,0,300,150);
              c.clearRect(window.x+=20,0,10,150);
            };window.draw()""".replace("COLOR", color)
            return self.snap(init, lambda ms: self.page.evaluate("window.draw()"), extra=True)
        a = sample("red")
        self.assertEqual(self.extended(a, sample("red"))["verdict"], "PASS")
        result = self.extended(a, sample("blue"))
        self.assertEqual(result["design_verdict"], "PASS")
        self.assertEqual(result["verdict"], "PASS")

    def test_missing_dependency(self):
        a = self.snap()
        self.assertEqual(self.extended(a, a, ["script demo.js"])["verdict"], "PASS")
        b = self.snap("document.querySelector('button').remove()")
        self.assertEqual(self.extended(a, b, ["font demo"])["verdict"], "FAIL")

    @unittest.skipUnless(
        os.getenv("VIDEO_FIXTURE"), "Set VIDEO_FIXTURE for real decoder tests"
    )
    def test_video(self):
        body = Path(os.environ["VIDEO_FIXTURE"]).read_bytes()
        self.page.route(
            "https://fixture.invalid/**",
            lambda r: r.fulfill(
                body=body,
                content_type="video/mp4",
                headers={"Access-Control-Allow-Origin": "*"},
            ),
        )

        def capture(t, src="demo"):
            self.page.set_content(
                PAGE
                + f'<video muted preload="auto" width=240 src="https://fixture.invalid/{src}.mp4"></video>'
            )
            self.page.wait_for_function(
                "document.querySelector('video').readyState>=2", timeout=10000
            )
            self.page.evaluate(
                """t=>new Promise(ok=>{const v=document.querySelector('video');v.onseeked=ok;v.currentTime=t})""",
                t,
            )
            return measure(self.page, advance=lambda ms: None)

        a = capture(0.1)
        self.check(a, capture(1.2), "PASS")
        self.check(a, capture(1.2, "other"), "FAIL", "media")
        self.check(a, self.snap(), "FAIL", "structure")


if __name__ == "__main__":
    unittest.main()
