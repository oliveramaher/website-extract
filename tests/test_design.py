"""Offline end-to-end fixture. Uses the same Chromium engine as the service."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from playwright.sync_api import sync_playwright
from service import artifacts, design, store
from service.paths import key

PAGE = """<!doctype html><html><head><style>
:root {--accent: #ff8866} h1 {color: var(--accent)}
section {min-height: 200px} details {padding: 15px}
</style></head><body><main>
<section><h1>A useful product</h1><p>Get started</p><img src="data:image/png;base64,QUJD"></section>
<section><h2>Common questions</h2>
<details><summary>Is it free?</summary><p>Yes, <a href="/info">learn more</a> here.</p></details>
<details><summary>Any limits?</summary><p>Five per day.</p></details>
</section></main></body></html>"""


class DesignTests(unittest.TestCase):
    def test_selectors_and_urls_are_preserved(self):
        resources = design.Resources()
        css = resources.css('#abc { fill: url(#abc); color: #abc; }')
        self.assertIn('#abc { fill: url(#abc);', css)
        self.assertIn('color: var(--swatch-1)', css)

    def test_editable_export(self):
        url = 'https://example.org/'
        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
            folder = Path(tmp)
            page, pack = folder/'example.zip', folder/'design.zip'
            with zipfile.ZipFile(page, 'w') as archive:
                archive.writestr('page.html', PAGE)
            browser = pw.chromium.launch()
            design.analyze(browser, folder, dict(url=url,id=key(url),mode='rendered'), page)
            hero, faq = store.metadata(pack)['sections']
            self.assertEqual(faq['role'], 'faq')
            self.assertEqual(artifacts.asset(page, pack, hero['assets'][0]), b'ABC')
            ref = artifacts.reference(page, pack, faq, 'reference')
            self.assertIn('data-repeat', ref['structure'])
            self.assertIn('Is it free?', json.dumps(ref['values']))
            self.assertNotIn('Is it free?', ref['structure'])
            self.assertIn('--swatch-', ref['palette'])
            standalone = artifacts.reference(page, pack, faq, 'html')
            bundle = artifacts.reference(page, pack, faq, 'zip')
            with zipfile.ZipFile(io.BytesIO(bundle)) as z:
                z.extractall(folder)
            def rebuild():
                subprocess.run([sys.executable,'-B','build.py'],cwd=tmp,check=True)
            rebuild()
            self.assertEqual(standalone, (folder/'index.html').read_bytes())
            values = folder/'values.json'
            values.write_text(values.read_text().replace('Is it free?', 'Edited question'))
            rebuild()
            view = browser.new_page(offline=True)
            view.goto((folder/'index.html').as_uri())
            self.assertIn('Edited question', view.locator('body').inner_text())
            self.assertNotIn('A useful product', view.locator('body').inner_text())
            view.locator('summary').first.click()
            self.assertTrue(view.locator('details').first.evaluate('el=>el.open'))
            browser.close()

    def test_accordion_respects_existing_handlers(self):
        from disclosures import offline_accordion
        markup = """<html><body><div data-slot="accordion-item">
          <button data-slot="accordion-trigger" aria-expanded="false">More</button>
          <div data-slot="accordion-content" data-state="closed">Details</div>
        </div></body></html>"""
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            view = browser.new_page(offline=True)
            view.set_content(offline_accordion(markup))
            trigger = view.locator('button')
            for target in ['true','false']:
                trigger.click()
                view.wait_for_function('state=>document.querySelector("button").ariaExpanded===state',arg=target,timeout=2000)
            trigger.evaluate("el=>el.onclick=()=>el.ariaExpanded='true'")
            trigger.click()
            view.wait_for_timeout(120)
            self.assertEqual(trigger.get_attribute('aria-expanded'), 'true')
            self.assertEqual(view.locator('[data-slot=accordion-content]').get_attribute('data-state'), 'closed')
            browser.close()

    def test_extract_bands_without_splitting_columns(self):
        from sections import identify
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(offline=True)
            page.set_content("""<style>nav,footer{height:60px}.band{height:760px}
                .grid{display:grid;grid-template-columns:1fr 1fr;height:800px}</style>
                <nav>Menu</nav><main><article><div><div class="band"><h1>Hero</h1></div>
                <section><h2>Features</h2></section><section class="grid">
                <article><h3>One</h3></article><article><h3>Two</h3></article></section>
                <div class="band"><h2>Reviews</h2></div></div></article>
                <footer>Contact</footer></main>""")
            items = identify(page,group=True)
            self.assertEqual([s['title'] for s in items], ['nav','Hero','Features','Reviews','footer'])
            self.assertEqual(page.locator(items[2]['path']+' article').count(),2)
            browser.close()
