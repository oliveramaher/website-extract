"""Generate editable section references from one offline page, never from a second live visit."""
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

from playwright.sync_api import sync_playwright
from .paths import DATA
from sections import identify, compile_region, sample
from stylesheets import inline_imports


# Replace large binary payloads with stable references before passing sections
# through the existing template compiler. Each asset is stored once per page.
URI = re.compile(r'data:((?:image|video|font|application)/[\w.+-]+);base64,[A-Za-z0-9+/]+=*')
COLOR = re.compile(r'(?<![\w-])(?:#[0-9a-f]{3,8}\b|(?:rgba?|hsla?|oklch|oklab)\([^(){};]+\))',re.I)
ASSET = re.compile(r'data:extract/([a-f0-9]{24})')
STYLES = '/* shared stylesheet */'


class Resources:
    def __init__(self):
        self.payloads={}
        self.assets={}
        self.colors={}

    def separate(self, text):
        def replace(m):
            if m[1].lower().endswith('javascript'):return ''
            token=hashlib.sha256(m[0].encode()).hexdigest()[:24]
            self.payloads[token]=m[0]
            self.assets[token]={'type':m[1],'bytes':len(m[0].split(',',1)[1].rstrip('='))*3//4}
            return 'data:extract/'+token
        return URI.sub(replace,text)

    def css(self, text):
        def replace(m):
            c=m[0]
            if c.startswith('#') and len(c) not in (4,5,7,9):return c
            return 'var('+self.colors.setdefault(c,'--swatch-'+str(len(self.colors)+1))+')'
        # Restrict color substitutions to declarations. Preserve selectors, URLs and fragment IDs.
        def decl(m):
            prop,value=m.groups()
            if 'url(' in value.lower() or 'selector(' in value.lower():return m[0]
            return prop+COLOR.sub(replace,value)
        return re.sub(r'(?<![\w-])([\w-]{1,120}\s*:\s*)([^;{}]+)',decl,text)

    def palette(self):
        return ':root {\n'+''.join(f'  {name}: {color};\n' for color,name in self.colors.items())+'}\n'


DESCRIBE = r"""e=>{
 const visible=n=>n.offsetWidth>0&&n.offsetHeight>0
 const css=n=>{const s=getComputedStyle(n);return {
   font:s.fontFamily,size:s.fontSize,weight:s.fontWeight,line:s.lineHeight,
   tracking:s.letterSpacing,align:s.textAlign,color:s.color,background:s.backgroundColor,
   radius:s.borderRadius,display:s.display,gap:s.gap,padding:s.padding,maxWidth:s.maxWidth}}
 const all=[e,...e.querySelectorAll('*')].filter(visible)
 const first=q=>all.find(x=>x.matches(q))
 const styles={container:css(e)}
 for(const [role,sel] of [['heading','h1,h2,h3'],['body','p'],['button','button,a[role=button],a[class*=btn]']]){
    const n=first(sel);if(n)styles[role]=css(n)
 }
 const q=sel=>all.filter(x=>x.matches(sel)).length
 const headings=all.filter(x=>x.matches('h1,h2,h3')).slice(0,5).map(x=>x.innerText.trim().slice(0,105))
 return {headings,styles,grouped:e.hasAttribute('data-grouped-bands'),examples:!!first('pre code,pre[class],code[class]'),
  cues:[...new Set(all.slice(0,200).flatMap(x=>
    [x.localName, ...String(x.className).split(/[^a-zA-Z]+/)].filter(k=>
     /^(bento|marquee|ticker|stats|metrics|quotes?|blockquote|counter|posts?|blog|news|cta|download|picker|sticky)$/i.test(k))))],
  layouts:[...new Set(all.slice(0,40).map(x=>getComputedStyle(x).display))],footer:!!e.closest('footer,[role=contentinfo]')&&!e.matches('section'),excerpt:e.innerText.trim().slice(0,320),width:e.offsetWidth,height:e.offsetHeight,
  label:[e.id,e.getAttribute('aria-label'),e.className].join(' ').slice(0,160),
  counts:{links:q('a'),buttons:q('button,[role=button]'),images:q('img,picture'),videos:q('video,canvas'),
          questions:q('details,[data-slot=accordion-trigger]'),inputs:q('input,textarea'),tables:q('table'),
          headings:q('h1,h2,h3'),h1:q('h1'),cards:q('article,[class*=card]')},
  background:(()=>{for(let node=e;node;node=node.parentElement){
     const c=getComputedStyle(node).backgroundColor
     if(c!=='rgba(0, 0, 0, 0)'&&c!=='transparent')return c
  }return 'rgb(255, 255, 255)'})(),
  motion:e.getAnimations({subtree:true}).length>0}
}"""

VISIBLE_STATE = r"""root=>{
 const states=window.__exportStates ||= new WeakMap()
 const visible=el=>{
    const box=el.getBoundingClientRect()
    return box.bottom>0 && box.top<innerHeight && box.width>0 && box.height>0
 }
 for(const el of [root,...root.querySelectorAll('[style*="opacity"]')]){
    if(visible(el)&&el.style.opacity!==''&&Number(el.style.opacity)>.96&&!el.closest('[aria-hidden=true]')){
       states.set(el,{style:el.getAttribute('style')})
    }
 }
 for(const el of root.querySelectorAll('video,canvas')){
   if(!visible(el)||el.style.backgroundImage||el.poster||el.clientWidth<50||el.clientHeight<50)continue
   try{
     let canvas=el
     if(el.localName==='video'){
       if(el.readyState<2)continue
       canvas=document.createElement('canvas')
       canvas.width=el.videoWidth;canvas.height=el.videoHeight
       canvas.getContext('2d').drawImage(el,0,0)
     }
     if(canvas.width*canvas.height>2500000)continue
     const frame=canvas.toDataURL('image/webp',.9)
     if(frame.length>100&&frame.length<2500000)states.set(el,{frame})
   }catch{}
 }
}"""


SNAPSHOT = r"""()=>{
 const doc=document.documentElement.cloneNode(true)
 // Restore only states actually observed while the same node was on screen.
 // A scroll callback may hide the hero again before the final DOM clone.
 const nodes=doc.querySelectorAll('*')
 document.documentElement.querySelectorAll('*').forEach((el,i)=>{
   const saved=window.__exportStates?.get(el)
   if(!saved)return
   if(saved.style && Number(el.style.opacity)<0.1 && el.style.opacity!==''){
      nodes[i].setAttribute('style',saved.style)
   }
   if(saved.frame){
     if(el.localName==='video')nodes[i].setAttribute('poster',saved.frame)
     else nodes[i].style.backgroundImage='url("'+saved.frame+'")'
     nodes[i].style.backgroundSize='100% 100%'
   }
 })
 const styles=[...document.styleSheets,...document.adoptedStyleSheets].map(s=>{
   try{
     let css=[...s.cssRules].map(r=>r.cssText).join('\n')
     // CSSOM expands shorthands containing var() into empty longhands when
     // a later property overrides part of the shorthand. Use the authored
     // declarations when they still describe the live sheet.
     const raw=s.ownerNode?.textContent
     if(raw && /(?:^|[;{])\s*[a-z][\w-]*:\s*;/i.test(css)){
       const probe=document.implementation.createHTMLDocument('')
       const style=probe.createElement('style')
       style.textContent=raw
       probe.head.append(style)
       const rules=style.sheet?.cssRules
       if(rules?.length===s.cssRules.length && [...rules].every((r,i)=>r.cssText===s.cssRules[i].cssText))css=raw
     }
     return s.media?.mediaText?'@media '+s.media.mediaText+'{'+css+'}':css
   }catch{return s.ownerNode?.textContent||''}
 }).join('\n')
 doc.querySelectorAll('script,style,link,meta,base,title,iframe,object,embed,noscript').forEach(n=>n.remove())
 for(const n of doc.querySelectorAll('*')){
   for(const a of [...n.attributes]){
     if(a.name.startsWith('on')||a.name==='srcdoc'||/^javascript:/i.test(a.value))n.removeAttribute(a.name)
   }
 }
 const head=doc.querySelector('head')
 for(const a of [...head.attributes])head.removeAttribute(a.name)
 head.innerHTML='<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data: blob:; media-src data: blob:; font-src data:; style-src \'unsafe-inline\'; script-src \'unsafe-inline\'; form-action \'none\'"><style>/* shared stylesheet */</style>'
 return [doc.outerHTML,styles]
}"""


def role(tag, info, index):
    c=info['counts']
    heading=' '.join(info['headings'][:2])
    title=(heading+' '+info['label']).lower()
    if tag=='footer' or 'footer' in info['label'].lower() or info.get('footer') or (
        c['links']>=5 and re.search(r'copyright|©',info['excerpt'],re.I)):return 'footer'
    if tag=='nav' or (tag=='header' and not c['h1']) or (index==0 and c['links']>=2 and info['height']<150):return 'navigation'
    if re.search(r'\bfaq[s]?\b|frequently asked|common questions',title):return 'faq'
    if index<3 and (c['h1'] or (c['headings']==1 and info['height']>=500 and c['links']<=4
                                and not info.get('grouped') and not info.get('examples'))):return 'hero'
    cues=set(info.get('cues',[]))
    if 'bento' in cues:return 'bento'
    if cues&{'ticker','marquee'} and not c['headings']:return 'marquee'
    if not c['headings'] and info['height']<300 and re.search(r'(.{8,}?)\s+\1',info['excerpt']):return 'marquee'
    if cues&{'posts','blog','news'} and (c['cards']>=2 or c['headings']>=3):return 'news'
    if cues&{'download','picker'} and 'download' in info['excerpt'].lower():return 'download'
    if 'cta' in cues or (index>1 and 0<c['links']<=3 and c['headings']==1 and info['height']<480 and
        re.search(r'get started|start free|try free|sign up|contact sales|learn more',info['excerpt'],re.I)):return 'cta'
    if c['questions'] and not c['h1'] and info['excerpt'].count('?') >= 2:return 'faq'
    if re.search(r'\bsponsors?\b|in partnership with',info['excerpt'][:90],re.I):return 'sponsors'
    if re.search(r'^(start building|welcome to|ready to)',heading,re.I) and c['links']<=3:return 'cta'
    if re.search(r'powered by|powering your|trusted by',heading+' '+info['excerpt'][:45],re.I):return 'logos'
    if info.get('grouped') and 'grid' in info.get('layouts',[]):return 'features'
    if 'become a sponsor' in info['excerpt'].lower():return 'sponsors'
    if re.search(r'latest news|recent posts',info['excerpt'],re.I):return 'news'

    for kind,pattern in [
        ('pricing',r'\bpricing\b|plans and|subscription|\bplans\b.*\bpro\b'),
        ('comparison',r'compare|comparison|alternative'),
        ('testimonials',r'testimonial|customers say|reviews|loved by|stars|stories'),
        ('logos',r'logos|trusted by|used by|top schools'),
        ('news',r'blog|news|latest|updates|articles'),
        ('cta',r'get started|start free|try it|download|sign up|subscribe|join us'),
        ('features',r'features|how it works|capabilities|benefits')]:
        if re.search(pattern,title):return kind
    if c['headings'] and (info.get('examples') or (c['headings']>=4 and 'grid' in info.get('layouts',[]))):return 'features'
    if c['tables']:return 'table'
    if c['inputs'] and not c['h1']:return 'form'
    if c['cards']>1:return 'cards'
    if c['videos']:return 'demo'
    if c['images']>=4:return 'gallery'
    if c['headings']>=3 and c['links']>=3:return 'cards'
    if c['headings'] and info['height']>=500 and c['links']<5:return 'features'
    if c['links']>=5:return 'directory'
    return 'content'


def summarize(s,info,index):
    kind=role(s['tag'],info,index)
    tags=[kind,s['tag'],*info.get('layouts',[])]
    for name,n in info['counts'].items():
        if n:tags.append(name)
    for style in info['styles'].values():
        tags.extend([style['display'],style['align']])
        if style['radius'] not in ('0px','0%'):tags.append('rounded')
    if info['motion']:tags.append('animated')
    rgb=re.findall(r'\d+',info.get('background') or '')
    if len(rgb)>=3:tags.append('dark' if sum(map(int,rgb[:3]))<310 else 'light')
    return {'number':index+1,'role':kind,'tag':s['tag'],'tags':sorted(set(tags)),
            'title':next((h for h in info['headings'] if h),s['title'][:100] if s['title'] not in (s['tag'],'') else kind.title()),
            **info}


def analyze(browser,folder,record,archive):
    # Load from a private temporary directory, in a context with networking off.
    with zipfile.ZipFile(archive) as z:
        page_file=folder/'page.html'
        page_file.write_bytes(z.read('page.html'))
    page=browser.new_page(offline=True,viewport={'width':1512,'height':862},service_workers='block')
    page.set_default_timeout(5000)
    page.goto(page_file.as_uri(),wait_until='domcontentloaded',timeout=20000)
    page.wait_for_timeout(850)
    regions=identify(page,group=True)
    if not regions:raise ValueError('No usable section boundaries')
    truncated=len(regions)>30
    regions=regions[:30]
    # Some apps replace the DOM during offline hydration. Capture both the
    # fallback markup and the measurements in the same browser task.
    paths = [r['path'] for r in regions]
    initial = None
    if record.get('mode')=='interactive':
        initial, baseline = page.evaluate(
            'paths=>[('+SNAPSHOT+')(),paths.map(path=>{const el=document.querySelector(path);'
            'return el?('+DESCRIBE+')(el):null})]', paths)
    samples={}
    errors=[]
    for i,region in enumerate(regions):
        try:
            root=page.locator(region['path'])
            root.evaluate('e=>e.scrollIntoView({block:"center",behavior:"instant"})')
            page.wait_for_timeout(90)
            if initial:
                if root.locator('video').count():page.wait_for_timeout(450)
                root.evaluate(VISIBLE_STATE)
            samples[i]=summarize(region,root.evaluate(DESCRIBE),i)
        except Exception as exc:
            errors.append([i+1,type(exc).__name__])
    page.evaluate('scrollTo({top:0,behavior:"instant"})')
    page.wait_for_timeout(250)
    if initial:
        try:
            page.wait_for_function('''()=>[...document.querySelectorAll("h1")].every(h=>{
              if(!h.offsetWidth||h.getBoundingClientRect().top>innerHeight)return true
              for(let n=h;n;n=n.parentElement)if(Number(getComputedStyle(n).opacity)<.98)return false
              return true
            })''',timeout=2000)
        except Exception:
            pass
    (html,css), complete = page.evaluate(
        'paths=>[('+SNAPSHOT+')(),paths.every(path=>document.querySelector(path))]', paths)
    if initial and (not complete or len(html)<len(initial[0])*0.15):
        html,css=initial
        for i,info in enumerate(baseline):
            if info:
                samples[i]={**summarize(regions[i],info,i),'initial_snapshot':True}
        samples=dict(sorted(samples.items()))
    plans={}
    if '<details' in html and record['mode']=='interactive':
        # Revisit the isolated page to record native open/close animations without
        # disturbing the initial snapshot. CSS transitions remain in shared CSS.
        try:
            plans=sample(page,folder,regions)
        except Exception as exc:
            print('Disclosure sampling skipped',type(exc).__name__)
    page.close()
    res=Resources()
    html=res.separate(html)
    css=res.css(res.separate(inline_imports(css)))
    html=re.sub(r' style="([^"]*)"',lambda m:' style="'+res.css(m[1])+'"',html)
    if len(html)>6_000_000:raise ValueError('Rendered DOM too large for section reference')
    compiler=browser.new_page(offline=True)
    compiler.evaluate('html=>{window.snapshot=[html]}',html)
    entries=[]
    print('Compiling',len(regions),'regions',flush=True)
    with zipfile.ZipFile(folder/'design.zip','w',zipfile.ZIP_DEFLATED,compresslevel=3) as out:
        for i,info in samples.items():
            try:
                meta=compile_region(compiler,folder,i,html,regions,plans)
                directory=folder/'chunks'/f'{i+1:02}'
                doc=(directory/'index.html').read_text()
                refs=sorted(set(ASSET.findall(doc)))
                info.update(lists=meta['lists'],assets=refs)
                if str(i) in plans:info['disclosure_animation']=True
                for file in ('values.json','structure.html','runtime.html.gz'):
                    out.write(directory/file,f"{i+1}/{file}")
                entries.append(info)
            except Exception as exc:
                print('Section error',str(exc)[:220],flush=True)
                errors.append([i+1,type(exc).__name__])
        if not entries:raise ValueError('No usable section references')
        manifest={**record,'sections':entries,
                  'skipped':[err for err in errors if err[0] not in {e['number'] for e in entries}],'candidates':len(regions),
                  'truncated':truncated,'section_mode':'rendered reference'}
        out.writestr('record.json',json.dumps(manifest,ensure_ascii=False))
        out.writestr('palette.css',res.palette())
        out.writestr('styles.css',css)
        out.writestr('assets.json',json.dumps(res.assets))
        # Deduplicate against the page archive. Store generated media only when
        # the page did not already contain the complete data URI.
        embedded={hashlib.sha256(m[0].encode()).hexdigest()[:24] for m in URI.finditer(page_file.read_text())}
        for token,value in res.payloads.items():
            if token not in embedded:out.writestr('extra/'+token,value)
    print(record['url'],len(entries),'sections',len(errors),'skipped',flush=True)


if __name__=='__main__':
    folder=Path(sys.argv[2])
    archive=DATA/(sys.argv[1]+'.zip')
    with zipfile.ZipFile(archive) as z:
        record=json.loads(z.read('record.json'))
    with sync_playwright() as pw:
        analyze(pw.chromium.launch(),folder,record,archive)
