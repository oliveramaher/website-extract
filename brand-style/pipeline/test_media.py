"""Small local fixture. No external site, framework or section detector required."""
from pathlib import Path
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright
from capture import run


def test_media():
    with sync_playwright() as pw, TemporaryDirectory() as tmp:
        browser = pw.chromium.launch()
        page = browser.new_page()
        # A silent canvas recording for the lazy video.
        video = bytes(page.evaluate("""async()=>{
          const c=document.createElement('canvas'),ctx=c.getContext('2d')
          const rec=new MediaRecorder(c.captureStream(20),{mimeType:'video/webm'})
          const result=new Promise(resolve=>rec.ondataavailable=async e=>
            resolve(Array.from(new Uint8Array(await e.data.arrayBuffer()))))
          rec.start()
          for(let i=0;i<10;i++){
            ctx.fillStyle=i%2?'red':'blue';ctx.fillRect(0,0,300,150)
            await new Promise(r=>setTimeout(r,60))
          }
          rec.stop()
          return result
        }"""))
        page.close()
        html = """<!doctype html><body style="height:3000px"><script>
          addEventListener('scroll',()=>{
            if(scrollY<900||document.querySelector('video'))return
            const img=new Image(),v=document.createElement('video')
            img.src='https://cdn.invalid/picture.svg'
            v.muted=true;v.loop=true;v.src='/clip.webm';v.play()
            document.body.append(img,v)
          })
        </script></body>"""
        def respond(route):
            if route.request.url.endswith('clip.webm'):
                route.fulfill(content_type='video/webm',body=video)
            elif route.request.url.endswith('.svg'):
                route.fulfill(content_type='image/svg+xml',body='<svg xmlns="http://www.w3.org/2000/svg" width="88" height="42"/>')
            else:
                route.fulfill(content_type='text/html',body=html)

        class Fixture:
            def new_page(self,**kwargs):
                page=browser.new_page(**kwargs)
                page.route('**/*',respond)
                return page
        run(Fixture(),'https://example.invalid/',Path(tmp),whole_only=True)
        page=browser.new_page(offline=True)
        page.goto((Path(tmp)/'page.html').as_uri())
        page.evaluate('scrollTo(0,1300)')
        page.wait_for_function("""()=>document.images[0]?.naturalWidth===88 &&
          document.querySelector('video')?.currentTime>0""",timeout=6000)
        assert not (Path(tmp)/'sections.json').exists()
        browser.close()


if __name__=='__main__':
    test_media()
