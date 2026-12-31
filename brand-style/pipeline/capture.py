"""Public homepage capture and offline single-file assembly."""
import os
import base64,json,re,subprocess,tempfile

def visual_track(body,mime):
    """Keep the original encoded video frames without audio or subtitle tracks."""
    from imageio_ffmpeg import get_ffmpeg_exe
    suffix='.webm' if mime=='video/webm' else '.mp4'
    with tempfile.TemporaryDirectory() as tmp:
        src=Path(tmp)/('input'+suffix)
        out=Path(tmp)/('visual'+suffix)
        src.write_bytes(body)
        subprocess.run([get_ffmpeg_exe(),'-nostdin','-loglevel','error','-protocol_whitelist','file',
                        '-f','webm' if suffix=='.webm' else 'mov','-i',str(src),'-map','0:v:0',
                        '-c:v','copy','-an','-map_metadata','-1',str(out)],check=True,timeout=30)
        return out.read_bytes()

from urllib.parse import urljoin,urlsplit
from pathlib import Path
from disclosures import offline_accordion
from playwright.sync_api import sync_playwright
here=Path(__file__).parent
def run(browser,url,folder,*,whole_only=False,service=False):
    folder.mkdir(exist_ok=True,parents=True)
    p=browser.new_page(viewport=dict(width=1512,height=862),service_workers='block',accept_downloads=False)
    if service:
        p.set_default_timeout(12000)
        p.route('**/*',lambda route:route.continue_() if route.request.url.startswith('https://') and route.request.resource_type not in ('websocket','eventsource') else route.abort())
    responses=[]
    observed=set()
    pending=set()
    finished=set()
    def track(req):
        if req.resource_type in ('image','media') and req.url.startswith(('http://','https://')):
            pending.add(req)
            observed.add(req.url)
    p.on('request',track)
    p.on('requestfinished',lambda req:pending.discard(req))
    p.on('requestfailed',lambda req:pending.discard(req))
    p.on('requestfinished',lambda req:finished.add(req))
    p.on('response',lambda r:responses.append(r))
    response=p.goto(url,wait_until='domcontentloaded',timeout=35000 if service else 150000)
    if service and (not response or not response.ok or 'html' not in response.headers.get('content-type','')):
        raise ValueError(f'Origin did not serve HTML (HTTP {response.status if response else 0})')
    url=p.url
    if service:
        (folder/'source.html').write_text(response.text())
        (folder/'url.txt').write_text(url)
    for width in [390,1512]:
        p.set_viewport_size(dict(width=width,height=862))
        for y in range(0,min(40000,p.evaluate('document.body.scrollHeight')),680):
            p.evaluate('y=>scrollTo({top:y,behavior:"instant"})',y)
            p.wait_for_timeout(95 if service else 220)
            observed.update(p.evaluate("""()=>[...document.querySelectorAll('video,video source,img')].flatMap(e=>[e.currentSrc,e.src,e.poster]).filter(x=>x&&/^https?:/.test(x))"""))
            # Let newly visible media start before scrolling it out of view.
            for _ in range(2 if service else 6):
                if not pending:break
                p.wait_for_timeout(100)
        p.wait_for_timeout(500 if service else 800)
    p.evaluate('scrollTo({top:0,behavior:"instant"})')
    p.wait_for_timeout(400)
    snapshot=None
    if not whole_only:
        from sections import identify
        state=identify(p)
        (folder/'root.json').write_text(json.dumps(p.evaluate("()=>document.documentElement.outerHTML.match(/^<html[^>]*>/i)[0]")))
        snapshot=None
        if not p.locator('main').count():
            snapshot,tracks=p.evaluate(OBSERVE,[s['path'] for s in state])
            (folder/'tracks.json').write_text(json.dumps(tracks))
            print('Section states',[(x['mode'],len(x.get('events',[]))) for x in tracks])
        print(url,[s['title'] for s in state])
        (folder/'sections.json').write_text(json.dumps(state,indent=2))
    sprites=p.eval_on_selector_all('use[href]',"els=>els.map(e=>e.getAttribute('href').split('#')[0]).filter(Boolean)")
    if not service and sprites and urlsplit(urljoin(url,sprites[0])).netloc==urlsplit(url).netloc:
        r=p.request.get(urljoin(url,sprites[0]))
        if r.ok and 'svg' in r.headers.get('content-type',''):
            (folder/'icons.svg').write_bytes(r.body())
            (folder/'sprite-path.txt').write_text(sprites[0])
    if service:
        p.evaluate('''async()=>{await Promise.race([document.fonts.ready,new Promise(r=>setTimeout(r,2000))])}''')
        info=p.evaluate('''()=>({title:document.title,text:document.body.innerText.trim().slice(0,80000),
          height:document.documentElement.scrollHeight,images:document.images.length})''')
        if re.search(r'just a moment|access denied|robot check|captcha|attention required|request blocked|security checkpoint|403 forbidden',info['title'],re.I) or len(info['text'])<30:
            raise ValueError('Challenge or insufficient visible content')
        (folder/'live.json').write_text(json.dumps(info))
        p.screenshot(path=folder/'preview.jpg',quality=72,timeout=10000)
    raw=(folder/'source.html').read_text() if service else response.text()
    (folder/'source.html').write_text(raw)
    # Lazy carousels may never intersect the viewport. Let Chromium resolve their
    # declared sources in the same page context, independent of scroll distance.
    loaded={r.url for r in responses if r.ok}
    deferred=[k for k in observed-loaded if re.search(r'\.(png|jpe?g|gif|webp|svg|avif)(?:[?#]|$)',k,re.I)]
    if deferred:
        p.evaluate("""async urls=>{
          await Promise.race([Promise.allSettled(urls.map(url=>{
            const img=new Image();img.src=url;return img.decode()
          })),new Promise(r=>setTimeout(r,8000))])
        }""",deferred)
    budget=4_000_000 if service and os.getenv('BROWSER_SMALL') else 65_000_000
    resources={}
    for r in list(responses):
        if service and r.request not in finished:continue
        if not r.ok or r.request.resource_type not in ('stylesheet','script','image','font','media'):continue
        if r.request.resource_type=='script' and urlsplit(r.url).netloc!=urlsplit(url).netloc:
            if not service or any(part in r.url.lower() for part in ('analytics','doubleclick','gtag','pixel.js','gtm.js','hotjar','sentry','segment.io')):continue
        try:
            mime=r.headers.get('content-type','').split(';')[0]
            if mime.startswith('audio/'):continue
            body=r.body()
            if r.status==206 and r.headers.get('content-range')!=f'bytes 0-{len(body)-1}/{len(body)}':continue
            if body:resources[r.url]=(mime,body)
            if service and sum(len(v) for _,v in resources.values())>budget:break
        except Exception as e:print(str(e)[:90])
    # Recover video requests that ended with only a byte range. Keep retries in
    # Chromium so service traffic still crosses the checked, budgeted proxy.
    if service:
        retry=sorted(k for k in observed-resources.keys() if k.startswith('https://')
                     and re.search(r'\.(mp4|webm|mov)(?:[?#]|$)',k,re.I))[:5]
        if retry:
            start=len(responses)
            try:
                p.evaluate("""async urls=>Promise.allSettled(urls.map(async url=>{
                  const r=await fetch(url,{credentials:"omit",signal:AbortSignal.timeout(9500)})
                  if(!r.ok||Number(r.headers.get('content-length'))>25000000){
                    await r.body?.cancel()
                    return
                  }
                  await r.arrayBuffer()
                })).then(()=>null)""",retry)
                for r in responses[start:]:
                    if r.url not in retry or r.request.resource_type!='fetch' or r.status!=200:continue
                    mime=r.headers.get('content-type','').split(';')[0]
                    if mime not in ('video/mp4','video/quicktime','video/webm'):continue
                    body=r.body()
                    if body and sum(len(v) for _,v in resources.values())+len(body)<=budget:
                        resources[r.url]=(mime,body)
            except Exception as exc:
                print('Incomplete media retry',type(exc).__name__)
    # Collect responsive variants and inactive template imagery.
    refs=p.evaluate("""()=>[...document.querySelectorAll('img,source')].flatMap(e=>[e.getAttribute('src'),...(e.getAttribute('srcset')||'').split(',').map(x=>x.trim().split(' ')[0])]).filter(Boolean)""")
    for key,(mime,body) in resources.items():
        if mime=='text/css':
            refs.extend(urljoin(key,m[1]) for m in re.finditer(r"""url\(["']?([^"')]+)["']?\)""",body.decode()))
    for path in ([] if service else dict.fromkeys(refs)):
        key=urljoin(url,path)
        if key not in resources and urlsplit(key).netloc==urlsplit(url).netloc:
            r=p.request.get(key)
            if r.ok:resources[key]=(r.headers['content-type'].split(';')[0],r.body())
    # Do not embed incomplete 206 responses as playable files.
    for key in ([] if service else sorted(observed-resources.keys())):
        if not re.search(r'\.(mp4|webm|mov)(?:[?#]|$)',key,re.I):continue
        try:
            r=p.request.get(key,timeout=12000)
            mime=r.headers.get('content-type','').split(';')[0]
            if r.status==200 and mime.startswith('video/'):resources[key]=(mime,r.body())
        except Exception as exc:print('Media unavailable',str(exc)[:100])
    for key,(mime,body) in list(resources.items()):
        if mime.startswith('audio/'):del resources[key]
        elif mime in ('video/mp4','video/quicktime','video/webm'):
            try:resources[key]=(mime,visual_track(body,mime))
            except (OSError,ValueError,subprocess.SubprocessError) as exc:
                print('Unavailable visual track',key[:100],str(exc)[:80])
                del resources[key]
    print('Observed',len(observed),'media URLs, missing',len(observed-resources.keys()))
    if service and sum(len(data) for mime,data in resources.values())>budget:raise ValueError('Page resource limit')
    log={k:[m,len(body)] for k,(m,body) in resources.items()}
    (folder/'media.json').write_text(json.dumps({'saved':log,'missing':sorted(observed-resources.keys())},indent=1))
    def data(key):
        mime,body=resources[key]
        if 'javascript' in mime and b'currentScript' in body:
            # Bundle loaders identify chunks by their original relative source.
            original=json.dumps(urlsplit(key).path)
            body=(';((s,path)=>{if(!s)return;const get=s.getAttribute.bind(s);s.getAttribute=k=>k==="src"?path:get(k);Object.defineProperty(s,"src",{value:new URL(path,"https://offline.invalid").href})})(document.currentScript,'+original+');\n').encode()+body
        return 'data:'+mime+';base64,'+base64.b64encode(body).decode()
    def css(key):
        def replace(m):
            path=urljoin(key,m[1])
            return 'url("'+data(path)+'")' if path in resources else m[0]
        return re.sub(r"""url\(["']?([^"')]+)["']?\)""",replace,resources[key][1].decode())
    styles={k:css(k) for k,(mime,v) in resources.items() if mime=='text/css'}
    assets={k:data(k) for k in resources if k not in styles}
    print(len(styles),'styles',len(assets),'assets')
    # Parse inertly, preserving original markup before scripts create dynamic content.
    doc=p.evaluate(BUNDLE,[raw,url,styles,assets])
    # Retain media that appears only in application code, including off-DOM
    # Image objects used to draw canvas textures. Install before hydration.
    media={k:assets[k] for k,(mime,_) in resources.items() if mime.startswith(('image/','video/'))}
    payload=json.dumps([url,media],separators=(',',':')).replace('<',r'\u003c')
    if media:
        boot='<script>('+MEDIA_RUNTIME+')(...'+payload+')</script>'
        doc=doc.replace('</head>',boot+'</head>',1) if '<script' not in doc else doc.replace('<script',boot+'<script',1)
    if service:
        # Keep the original downloaded JS even if the preferred preview is static.
        scripts={k:v for k,(mime,v) in resources.items() if 'javascript' in mime}
        if scripts:
            directory=folder/'scripts'
            directory.mkdir(exist_ok=True)
            index={}
            for n,(name,body) in enumerate(scripts.items()):
                (directory/f'{n}.js').write_bytes(body)
                index[f'{n}.js']=name
            (directory/'index.json').write_text(json.dumps(index))
    (folder/'bundle.html').write_text(doc)
    if snapshot:
        rendered=p.evaluate(BUNDLE,[snapshot,url,styles,{k:v for k,v in assets.items() if 'javascript' not in v[:60]}])
        (folder/'rendered.html').write_text(rendered)
    elif (folder/'rendered.html').exists():
        (folder/'rendered.html').unlink()
    (folder/"url.txt").write_text(url)
    if service:
        # A cloned canvas has no drawing buffer. Keep one visible frame in the
        # static fallback only. Never replace the original script-driven canvas.
        frames={}
        for i,node in enumerate(p.locator('canvas').all()[:8]):
            box=node.bounding_box()
            if not box or min(box['width'],box['height'])<60 or box['width']*box['height']>2400000:continue
            try:
                raw_frame=node.screenshot(timeout=2200)
                frames[str(i)]='data:image/png;base64,'+base64.b64encode(raw_frame).decode()
            except Exception:
                continue
        if frames:
            p.evaluate('scrollTo({top:0,behavior:"instant"})')
            p.wait_for_timeout(400)
        rendered=p.evaluate('''frames=>{const copy=document.documentElement.cloneNode(true);
        copy.querySelectorAll('canvas').forEach((el,i)=>{
          if(frames[i])el.style.background='center / 100% 100% no-repeat url("'+frames[i]+'")'
        })
        const imgs=copy.querySelectorAll('img')
        document.querySelectorAll('img').forEach((img,i)=>{
          // Preserve lazy loaders' actual choice, including when src is a spacer GIF.
          if(img.naturalWidth>1 && img.currentSrc.startsWith('https:')){
            imgs[i].src=img.currentSrc
            imgs[i].loading='eager'
          }
        })
        copy.querySelectorAll('script,iframe,object,embed,base,meta[http-equiv]').forEach(x=>x.remove())
        return '<!doctype html>'+copy.outerHTML}''',frames)
        static=p.evaluate(BUNDLE,[rendered,url,styles,media])
        (folder/'snapshot.html').write_text(offline_accordion(static))
    p.close()
    prepare(folder)
def prepare(folder):
    doc=(folder/'bundle.html').read_text()
    runtime=RUNTIME
    doc=doc.replace('<script ', '<script>'+runtime+'</script><script ',1)
    (folder/'page.html').write_text(offline_accordion(doc))


BUNDLE = r"""([html,url,css,assets])=>{
 const doc=new DOMParser().parseFromString(html,'text/html')
 const abs=s=>{try{return new URL(s,url).href}catch{return ''}}
 function process(root){
   for(const el of root.querySelectorAll('[style*="url("]')){
     const style=el.getAttribute('style')
     el.setAttribute('style',style.replace(/url\(\s*["']?([^"')]+)["']?\s*\)/g,
       (raw,path)=>assets[abs(path)]?'url("'+assets[abs(path)]+'")':raw))
   }
   for(const e of root.querySelectorAll('link,script[src],img,source,video,template')){
     if(e.matches('template')){process(e.content);continue}
     if(e.matches('link')){
       const key=abs(e.getAttribute('href'))
       if(css[key]&&e.relList.contains('stylesheet')){
         const style=doc.createElement('style');style.dataset.archive=e.getAttribute('href');style.textContent=css[key];e.replaceWith(style)
       }else if(!['canonical','alternate'].includes(e.rel))e.remove()
       continue
     }
     for(const attr of ['src','poster']){
       const value=e.getAttribute(attr)
       if(!value)continue
       const key=abs(value)
       if(assets[key]){if(e.matches('script'))e.dataset.archive=value;e.setAttribute(attr,assets[key])}
       else if(e.matches('script'))e.remove()
     }
     const set=e.getAttribute('srcset')
     if(set&&e.matches('picture > source')&&set.startsWith('data:image/gif;base64,')&&set.length<155){
       const fallback=e.parentElement.querySelector('img')?.getAttribute('src')
       if(fallback&&(assets[abs(fallback)]||fallback.startsWith('data:image/')))e.remove()
     }
     if(set&&!set.includes('data:')){
       const saved=set.split(',').map(s=>{
         const [value,...rest]=s.trim().split(/\s+/)
         const local=assets[abs(value)]
         return local?[local,...rest].join(' '):null
       }).filter(Boolean)
       if(saved.length)e.setAttribute('srcset',saved.join(', '))
       else e.removeAttribute('srcset')
     }
   }
 }
 process(doc)
 for(const a of doc.querySelectorAll('a[href]'))if(a.getAttribute('href').startsWith('/'))a.href=abs(a.getAttribute('href'))
 const policy=doc.createElement('meta')
 policy.httpEquiv='Content-Security-Policy'
 policy.content="default-src 'none'; script-src data: blob: 'unsafe-inline' 'unsafe-eval'; style-src 'unsafe-inline' data:; img-src data: blob:; media-src data: blob:; font-src data:; connect-src 'none'; form-action 'none'"
 doc.head.prepend(policy)
 return '<!doctype html>\n'+doc.documentElement.outerHTML
}
"""

RUNTIME = r"""// Some module loaders request styles and scripts again during hydration.
// Resolve these from the embedded originals, retaining the offline policy.
(()=>{
 const local=key=>[...document.querySelectorAll('[data-archive]')].find(e=>e.dataset.archive===key)
 for(const op of ['appendChild','insertBefore']){
   const insert=Node.prototype[op]
   Node.prototype[op]=function(node,...args){
     if(node instanceof HTMLScriptElement || node instanceof HTMLLinkElement){
       const key=node.getAttribute(node.localName==='link'?'href':'src')
       const saved=key&&local(key)
       if(saved?.localName==='style')node.href='data:text/css;charset=utf-8,'+encodeURIComponent(saved.textContent)
       else if(saved?.localName==='script')node.src=Element.prototype.getAttribute.call(saved,"src")
     }
     return insert.call(this,node,...args)
   }
 }
})()
"""

OBSERVE = r"""async paths=>{
 const frames=[], wait=t=>new Promise(r=>setTimeout(r,t))
 const copy=document.documentElement.cloneNode(true)
 for(const path of paths){
   const el=document.querySelector(path), target=copy.querySelector(path)
   if(!el||!target)throw Error('Missing capture root '+path)
   el.scrollIntoView({block:'center',behavior:'instant'})
   await wait(140)
   // Keep the poster when a remote player replaces it. Playback requires separate validation.
   if(el.querySelector('video')){frames.push({mode:'media'});continue}
   const root=el.cloneNode(true)
   target.replaceWith(root)
   const attrs=['opacity','transform','style','d','visibility','display']
   const nodes=[el,...el.querySelectorAll('*')], copies=[root,...root.querySelectorAll('*')]
   const events=[],ids=new Set()
   const observer=new MutationObserver(changes=>{
     for(const m of changes)ids.add(m.target)
   })
   observer.observe(el,{attributes:true,subtree:true,attributeFilter:attrs})
   const start=performance.now(), prev=new Map()
   let changed=false
   for(let j=0;j<52;j++){
     await wait(75)
     if(!j&&!ids.size)await wait(950)
     if(!j&&!ids.size)break
     const batch=[]
     for(const n of ids){
       const i=nodes.indexOf(n)
       if(i<0){changed=true;continue}
       for(const a of attrs){
         const key=i+':'+a,value=n.getAttribute(a)
         if(value===(prev.has(key)?prev.get(key):copies[i].getAttribute(a)))continue
         if(value?.length>3000||/url\((?!#)/.test(value))continue
         prev.set(key,value)
         copies[i].setAttribute('data-track',i)
         batch.push([i,a,value])
       }
     }
     ids.clear()
     if(batch.length)events.push([Math.round(performance.now()-start),batch])
   }
   observer.disconnect()
   // A changing subtree cannot be replayed by addressing the previous children.
   // Preserve the visible state rather than mutating detached nodes.
   if(changed||!events.length){
     root.replaceWith(el.cloneNode(true))
     events.length=0
   }
   frames.push({mode:events.length?'sampled':'snapshot',changed,events})
 }
 copy.querySelectorAll('script').forEach(e=>e.remove())
 return ['<!doctype html>'+copy.outerHTML,frames]
}
"""


MEDIA_RUNTIME = r"""(base,media)=>{
 const lookup=v=>{
   if(!v||/^(data:|blob:|#)/i.test(v))return v
   try{return media[new URL(v,base).href]||v}catch{return v}
 }
 const srcset=v=>typeof v!=='string'||v.includes('data:')?v:
   v.split(',').map(part=>part.trim().replace(/^\S+/,lookup)).join(', ')
 const attr=Element.prototype.setAttribute
 const types=[HTMLImageElement,HTMLMediaElement,HTMLSourceElement]
 for(const Type of types){
   const proto=Type.prototype
   proto.setAttribute=function(k,v){
     const key=k.toLowerCase()
     return attr.call(this,k,key==='srcset'?srcset(v):['src','poster'].includes(key)?lookup(v):v)
   }
 }
 for(const Type of [...types,HTMLVideoElement]){
   for(const prop of ['src','poster','srcset']){
     const desc=Object.getOwnPropertyDescriptor(Type.prototype,prop)
     if(!desc?.set)continue
     Object.defineProperty(Type.prototype,prop,{...desc,set(v){
       desc.set.call(this,prop==='srcset'?srcset(v):lookup(v))
     }})
   }
 }
}"""
