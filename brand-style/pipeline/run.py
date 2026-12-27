"""One shared extraction, generation, interaction testing and library command."""
import argparse,asyncio,json
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright
from capture import run
from sections import generate
from verify import reference, main as verify
from library import create
from variables import build

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('urls',nargs='+')
parser.add_argument('--stage',choices=['all','whole','capture','chunks','verify','library','build'],default='all')
args=parser.parse_args()
folders=[Path('output/shared')/urlsplit(u).hostname for u in args.urls]
if args.stage in ('all','whole','capture','chunks'):
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        for url,folder in zip(args.urls,folders):
            if args.stage!='chunks':run(browser,url,folder,whole_only=args.stage=='whole')
            if args.stage not in ('whole','capture'):generate(browser,folder)
if args.stage in ('all','verify'):
    for folder in folders:asyncio.run(reference(folder))
    asyncio.run(verify(folders))
if args.stage in ('build','library'):
    for folder in folders:
        for section in (folder/'chunks').glob('*/runtime.html.gz'):
            build(section.parent)
if args.stage in ('all','library','build'):create(folders)
if args.stage in ('all','verify'):
    for folder in folders:
        for w in [390,1512]:
            errors=json.loads((folder/f'reference-{w}.json').read_text())['errors']
            results=json.loads((folder/'chunks'/f'test-{w}.json').read_text())
            if errors or any(row['errors'] or row.get('diff') for row in results.values()):
                raise SystemExit(f'Review {folder} at {w}px')
