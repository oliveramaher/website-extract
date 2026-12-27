"""Offline regression for grouped copy and structural reuse."""
from playwright.sync_api import sync_playwright
from sections import SKIN
from variables import RENDER


def test_copy():
    html = """<section>
      <h1>One <em>short</em> heading</h1>
      <p>Read <a href="/help"><b>this</b></a> and <i>that</i>.</p>
      <nav><a href="/a" class="link mobile">First</a><a href="/b" class="link">Second</a></nav>
      <button><strong>Try</strong> it</button>
    </section>"""
    regions = [dict(path='section', tag='section', groups=[
        dict(members=['nav a:first-child','nav a:last-child'])])]
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(offline=True)
        chunk = page.evaluate(SKIN, [html, regions, 0])
        data = chunk['values']
        assert data == dict(heading='One short heading', text='Read this and that.',
                            button='Try it', links=[dict(href='/a', link='First'),
                                                   dict(href='/b', link='Second')]), data
        assert len(chunk['loops']['links']) == 1

        def load():
            page.set_content(page.evaluate('c=>{'+RENDER+
                'return render(c.values,c.shape,c.loops,c.assets)}',chunk))

        load()
        assert page.locator('p a b').inner_text() == 'this'
        assert page.locator('nav a.mobile').count() == 1
        data.update(heading='New',text='Plain <b>text</b>',button='Submit')
        load()
        assert page.locator('p').inner_text() == data['text']
        assert page.locator('p a,h1 em,button strong').count() == 0
        assert page.locator('nav a').count() == 2
        mixed = """<section>
          <h1>First<br><span>second<picture><img alt=""></picture></span></h1>
          <p>One <!-- -->complete<!-- --> sentence</p>
          <div><strong>Title</strong>Byline</div>
        </section>"""
        chunk = page.evaluate(SKIN, [mixed, [dict(path='section',tag='section',groups=[])], 0])
        assert chunk['values']==dict(heading='First\nsecond',text='One complete sentence',
                                     text2='Title',text3='Byline')
        chunk['values']['heading']='Replacement'
        load()
        assert page.locator('h1 img').count()==1
        assert page.locator('h1').inner_text()=='Replacement'
        browser.close()


if __name__ == '__main__':
    test_copy()
