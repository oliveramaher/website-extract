"""Disposable Playwright job. Persist a page before doing any section analysis."""
import json
import re
import sys
import time
import zipfile
from pathlib import Path

from .network import normalize, public_browser
from .paths import DATA, key
from playwright.sync_api import sync_playwright
from capture import run


def inspect_offline(browser, file):
    page = browser.new_page(offline=True, viewport={'width':1512,'height':862}, service_workers='block')
    try:
        page.goto(file.resolve().as_uri(),wait_until='domcontentloaded',timeout=15000)
        page.wait_for_timeout(900)
        page.evaluate('scrollTo({top:document.documentElement.scrollHeight,behavior:"instant"})')
        page.wait_for_timeout(750)
        page.evaluate('scrollTo({top:0,behavior:"instant"})')
        page.wait_for_timeout(950)
        return page.evaluate("""()=>({text:document.body.innerText.trim().slice(0,80000),
          height:document.documentElement.scrollHeight,images:document.images.length,
          broken:[...document.images].filter(e=>e.offsetWidth&&e.complete&&(!e.naturalWidth||(e.naturalWidth===1&&e.offsetWidth>50&&e.offsetHeight>16))).length})""")
    finally:
        page.close()


def needs_snapshot(live, offline, coverage):
    return (coverage < 0.90 or len(offline['text']) < 30 or offline.get('broken', 0) > 0
            or offline.get('height', 0) < live['height'] * 0.94)


def prefer_snapshot(live, current, snapshot, coverage, alternate):
    if not snapshot.get('text') or alternate < coverage - 0.025:
        return False
    height = live['height']
    restored = (current.get('height', 0) < height * 0.94 and
                abs(snapshot['height']-height) < abs(current.get('height', 0)-height) * 0.5)
    return alternate > coverage + 0.05 or restored or snapshot['broken'] < current.get('broken', 0)


def capture(url, folder):
    with sync_playwright() as pw, public_browser(pw) as b:
        run(b,url,folder,whole_only=True,service=True)
        live=json.loads((folder/'live.json').read_text())
        def score(check):
            words=lambda t:set(re.findall(r'\w+',t.lower()))
            original=words(live['text'])
            return len(original & words(check['text'])) / max(1,len(original))
        try:
            offline=inspect_offline(b,folder/'page.html')
        except Exception:
            offline={'text':''}
        mode='interactive'
        if needs_snapshot(live, offline, score(offline)):
            try:
                fallback=inspect_offline(b,folder/'snapshot.html')
            except Exception:
                fallback={'text':''}
            if prefer_snapshot(live,offline,fallback,score(offline),score(fallback)):
                mode='rendered'
                offline=fallback
                (folder/'snapshot.html').replace(folder/'page.html')
        if not offline['text'] or score(offline)<0.3:
            raise ValueError('Offline page did not reproduce enough live text')
        media=json.loads((folder/'media.json').read_text())
        info=dict(id=key(url),url=url,final_url=(folder/'url.txt').read_text(),title=live['title'][:180],
                  created=int(time.time()),mode=mode,assets=len(media['saved']),missing=len(media['missing']),
                  text_coverage=round(score(offline),3),live_height=live['height'],offline_height=offline['height'],
                  broken_images=offline['broken'])
        (folder/'record.json').write_text(json.dumps(info,ensure_ascii=False))
        with zipfile.ZipFile(folder/'page.zip','w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
            for script in (folder/'scripts').glob('*'):
                z.write(script,'scripts/'+script.name)
            for name in ['record.json','page.html','source.html','media.json','preview.jpg']:
                z.write(folder/name,name)
        print(info,flush=True)


if __name__=='__main__':
    capture(normalize(sys.argv[1]),Path(sys.argv[2]))
