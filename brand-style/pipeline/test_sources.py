"""Check lossless rebuilds and actual edits in disposable, offline copies."""
import json,re,shutil,tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from variables import ROOT,build,render

def check(browser,folder):
    raw=(folder/'index.html').read_bytes()
    assert render(folder).encode()==raw,folder
    data=json.loads((folder/'values.json').read_text())
    if not data.get('questions'):return
    with tempfile.TemporaryDirectory() as tmp:
        target=Path(tmp)
        for f in ['values.json','palette.css','structure.html','runtime.html.gz']:
            shutil.copy(folder/f,target/f)
        page=browser.new_page(offline=True)
        page.goto((folder/'index.html').resolve().as_uri())
        title=page.locator('h2').first
        old=title.evaluate('el=>getComputedStyle(el).color')
        palette=target/'palette.css'
        shades=page.evaluate("""()=>{const probe=document.createElement('span');document.body.append(probe);
          return [...document.querySelector('#chunk-palette').sheet.cssRules[0].style].filter(k=>{
            probe.style.color='var('+k+')'
            return getComputedStyle(probe).color===getComputedStyle(document.querySelector('h2')).color
          })}""")
        css=palette.read_text()
        for k in shades:css=re.sub(re.escape(k)+r': #[\da-fA-F]+;',k+': #a13863;',css)
        palette.write_text(css)
        data['heading']='External <heading> & test'
        data['questions'].append(dict(question='Added question',answer='Added answer',open=False,id=''))
        (target/'values.json').write_text(json.dumps(data))
        build(target)
        page.goto((target/'index.html').as_uri())
        page.wait_for_timeout(800)
        assert title.inner_text()==data['heading']
        assert page.locator('details').count()==len(data['questions'])
        color=title.evaluate('el=>getComputedStyle(el).color')
        assert color=='rgb(161, 56, 99)' and color!=old,(old,color)
        last=page.locator('details').last
        last.locator('summary').click()
        page.wait_for_timeout(550)
        assert last.evaluate('el=>el.open') and 'Added answer' in last.inner_text()
        print(folder.parent.parent.name,len(data['questions']),color,'OK')
        page.close()

if __name__=='__main__':
    with sync_playwright() as pw:
        b=pw.chromium.launch()
        for f in ROOT.glob('*/chunks/*/runtime.html.gz'):check(b,f.parent)
