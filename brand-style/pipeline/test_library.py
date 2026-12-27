from pathlib import Path
from playwright.sync_api import sync_playwright
from tempfile import TemporaryDirectory
root=Path('output/shared')
with sync_playwright() as pw,TemporaryDirectory() as temp:
    browser=pw.chromium.launch()
    p=browser.new_page(offline=True,viewport=dict(width=1450,height=900))
    p.set_default_timeout(9000)
    errors=[]
    p.on('pageerror',lambda e: errors.append(str(e)[:110]))
    p.goto((root/'library.html').resolve().as_uri())
    p.wait_for_timeout(1600)
    print(errors[:2])
    for key in p.locator('#site option').all_text_contents():
        p.select_option('#site',key)
        p.wait_for_timeout(550)
        accordion=p.frames[1].locator('[data-slot=accordion-trigger]')
        if accordion.count():
            initial=accordion.count()
            p.get_by_text('+ Add item',exact=True).click()
            p.wait_for_timeout(750)
            assert accordion.count()==initial+1
            accordion.last.click()
            p.wait_for_timeout(500)
            assert accordion.last.get_attribute('aria-expanded')=='true'
            print(key,accordion.count(),'accordion OK')
            continue
        p.locator('#fields button').first.click()
        p.get_by_text('+ Add item',exact=True).click()
        p.wait_for_timeout(650)
        f=p.frames[1]
        print(key,f.locator('details').count(),f.locator('h2').first.inner_text())
        assert f.locator('details').count()==4
        if key.startswith('chat'):
            p.screenshot(path=root/'studio.jpg',quality=84)
        with p.expect_download() as save:
            p.locator('#save').click()
        target=Path(temp)/'faq.html'
        save.value.save_as(target)
        q=browser.new_page(offline=True)
        q.goto(target.as_uri())
        q.wait_for_timeout(850)
        result=q.locator('details').last.evaluate("""async el=>{
          const states=[]
          for(let j=0;j<2;j++){
            const start=performance.now(),sizes=new Set([el.offsetHeight])
            el.querySelector('summary').click()
            while(performance.now()-start<550){await new Promise(requestAnimationFrame);sizes.add(el.offsetHeight)}
            states.push([el.open,sizes.size>2])
          }
          return states
        }""")
        print(result)
        assert result==[[True,True],[False,True]]
        q.close()
    print(errors[:4])
