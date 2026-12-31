import unittest
from playwright.sync_api import sync_playwright
from service.job import needs_snapshot, prefer_snapshot
from capture import BUNDLE


class Playback(unittest.TestCase):
    def test_missing_lower_band_despite_matching_intro(self):
        live = {'height': 8000}
        current = {'height': 6900, 'text': 'Matching introduction' * 3, 'broken': 0}
        self.assertTrue(needs_snapshot(live, current, 1))
        restored = dict(current, height=8000)
        self.assertTrue(prefer_snapshot(live, current, restored, 1, 1))
        self.assertFalse(prefer_snapshot(live, current, restored, 1, .6))
        self.assertFalse(needs_snapshot(live, restored, 1))

    def test_spacer_and_uncached_resolutions(self):
        raw = """<picture><source srcset="data:image/gif;base64,AAAA">
                 <img src="/a.png" srcset="/a.png 1x, /b.png 2x"></picture>"""
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            p = browser.new_page(offline=True)
            result = p.evaluate(BUNDLE, [raw, 'https://example.org/', {},
                                         {'https://example.org/a.png':'data:image/png;base64,AAAA'}])
            self.assertNotIn('image/gif', result)
            self.assertNotIn('/b.png', result)
            self.assertIn('data:image/png;base64,AAAA 1x', result)
            browser.close()
