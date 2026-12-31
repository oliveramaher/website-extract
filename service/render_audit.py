"""Render isolated exports and flag large layout changes for manual inspection."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
from threading import Lock

from playwright.sync_api import sync_playwright
from . import store, artifacts
from .design import DESCRIBE
from .paths import DATA

OUTPUT = Lock()


def issues(original, rendered):
    flags = []
    height = original.get('height', 0)
    if height and (rendered['height'] < height * .45 or rendered['height'] > height * 1.9):
        flags.append('height')
    if original.get('excerpt') and not rendered.get('excerpt'):
        flags.append('empty')
    before = original.get('styles',{}).get('heading',{})
    after = rendered['styles'].get('heading',{})
    if before and not after:
        flags.append('heading absent')
    elif before and before['size'].endswith('px') and after['size'].endswith('px'):
        if abs(float(before['size'][:-2])-float(after['size'][:-2])) > 5:
            flags.append('heading size')
    return flags


def check(batch):
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp)/'index.html'
        browser = pw.chromium.launch()
        for item in batch:
            ident=item['id']
            page,design=store.path_for(ident,'page'),store.path_for(ident,'design')
            view=browser.new_page(viewport=dict(width=1512,height=862),offline=True,service_workers='block')
            view.set_default_timeout(4000)
            for section in store.metadata(design)['sections']:
                try:
                    f.write_bytes(artifacts.reference(page,design,section,'html'))
                    view.goto(f.as_uri(),wait_until='domcontentloaded',timeout=12000)
                    view.evaluate('()=>Promise.race([document.fonts.ready.then(()=>true),new Promise(r=>setTimeout(r,1500))])')
                    rendered=view.locator('[data-export-root]').first.evaluate(DESCRIBE)
                    flags=issues(section,rendered)
                    if rendered['styles'].get('heading'):
                        try:
                            view.wait_for_function('''()=>[...document.querySelectorAll('[data-export-root]:is(h1,h2,h3),[data-export-root] :is(h1,h2,h3)')].some(h=>{
                              if(!h.offsetWidth)return false
                              for(let n=h;n;n=n.parentElement)if(Number(getComputedStyle(n).opacity)<.05)return false
                              return true
                            })''',timeout=4500)
                        except Exception:
                            flags.append('heading hidden')
                except Exception as exc:
                    flags=[type(exc).__name__]
                yield dict(url=item['url'],number=section['number'],review=flags)
            view.close()
        browser.close()


def report(batch):
    for result in check(batch):
        with OUTPUT:
            print(json.dumps(result),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jobs',type=int,choices=[1,2,3],default=2)
    parser.add_argument('--id',action='append',help='Only inspect the given capture ID')
    args=parser.parse_args()
    batch=json.loads((DATA/'batch.json').read_text())
    if args.id:
        batch=[item for item in batch if item['id'] in args.id]
    with ThreadPoolExecutor(args.jobs) as pool:
        list(pool.map(report,[batch[i::args.jobs] for i in range(args.jobs)]))
