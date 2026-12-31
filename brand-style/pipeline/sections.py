"""Detect live section boundaries and isolate runnable DOM trees."""
import base64,json,re,sys
from pathlib import Path
from disclosures import ACCORDION
from entrances import ENTRANCES
from playwright.sync_api import sync_playwright
from variables import REPEATS,BINDINGS,RENDER,encode,extract_sources,build

def identify(page, *, group=False):
    return page.evaluate(DISCOVER.replace('//REPEATS',REPEATS),group)

DISCOVER = r"""group=>{
 const visible=e=>e.offsetHeight>24&&e.offsetWidth>innerWidth*.3&&!(getComputedStyle(e).position==="fixed"&&!e.innerText.trim())
 const path=e=>e===document.body?'body':path(e.parentElement)+'>'+e.localName+':nth-of-type('+([...e.parentElement.children].filter(c=>c.localName===e.localName).indexOf(e)+1)+')'
 const main=document.querySelector('main,[role=main]')||document.body
 const children=e=>[...e.children].filter(visible)
 const stacked=parts=>parts.every((el,i)=>!i||el.getBoundingClientRect().top>=parts[i-1].getBoundingClientRect().bottom-8)
 function split(e,depth=0){
   const parts=children(e)
   if(!parts.length||depth>12)return [e]
   if(parts.length===1&&parts[0].children.length&&
      (!parts[0].matches('section,article')||parts[0].offsetHeight>innerHeight*2))return split(parts[0],depth+1)
   // Do not turn every paragraph or feed entry in a long article into a section.
   if(depth>0&&parts.length>5&&parts.filter(x=>x.matches('p,pre,details,article,li')).length>parts.length*.5)return [e]
   return parts.flatMap(c=>{
     const items=children(c)
     if(c.matches('footer')&&items.length===2&&items[0].matches('section')&&
         items[0].querySelector('h2,h3')&&items[1].querySelectorAll('a').length>=3)return items
     if(!c.matches('div,article,main,section'))return [c]
     if(c.offsetHeight<innerHeight*2){
       // A short standalone closing CTA may share a background with the gallery.
       if(c.offsetHeight>innerHeight && items.length===1){
         const pair=[...items[0].children].filter(x=>x.offsetHeight>70&&x.offsetWidth>150)
         if(pair.length===2&&stacked(pair)&&pair.every(x=>x.querySelector('h2'))&&
            pair[0].querySelectorAll('img').length>=3&&pair[1].querySelector('a,button')&&
            pair[1].innerText.length<140)return pair
       }
       return [c]
     }
     // Descend through layout shells, keeping side-by-side columns and lists intact.
     let inner=c
     for(let i=0;i<8;i++){
       const kids=children(inner)
       if(kids.length!==1||kids[0].offsetHeight<inner.offsetHeight*.8)break
       inner=kids[0]
     }
     const bands=children(inner)
     const headed=bands.filter(x=>x.querySelector('h1,h2')||x.matches('header,footer,section'))
     if(bands.length>5&&bands.filter(x=>x.matches('p,pre,details,article,li')).length>bands.length*.5)return [c]
     const pageShell=c.matches('div')&&c.offsetHeight>e.offsetHeight*.7&&parts.some(p=>p.matches('header,footer,nav'))
     if(pageShell&&bands.length>1)return split(inner,depth+1)
     if(bands.length>=2&&headed.length>=2&&stacked(bands)&&
         bands.every(x=>x.offsetWidth>=inner.offsetWidth*.65))return split(inner,depth+1)
     return [c]
   })
 }
 const external=[...document.querySelectorAll('header,nav,footer,[role=navigation],[role=contentinfo]')]
   .filter(e=>!main.contains(e)&&!e.contains(main)&&visible(e))
 const regions=[...new Set([...split(main),...external.filter(e=>!external.some(x=>x!==e&&x.contains(e)))])]
   .sort((a,b)=>a.compareDocumentPosition(b)&4?-1:1)
 const result=[]
 for(let i=0;i<regions.length;i++){
   let e=regions[i],next=regions[i+1]
   if(!e.innerText.trim()&&!e.querySelector('svg,img,video,canvas,iframe,button,input')&&
      getComputedStyle(e).backgroundImage==='none'&&e.offsetHeight<180&&!e.children.length)continue
   // Only the disposable service DOM can be wrapped. Legacy callers reuse live selectors.
   if(group&&next&&e.matches('h2,h3')&&next.parentElement===e.parentElement&&
      !next.matches('h1,h2,h3,header,nav,footer,section')){
      const wrap=document.createElement('section')
      e.before(wrap);wrap.append(e)
      while(i+1<regions.length){
        const sibling=regions[i+1]
        if(sibling.parentElement!==wrap.parentElement||sibling.matches('h1,h2,h3,header,nav,footer,section'))break
        wrap.append(sibling);i++
      }
      e=wrap
   }else if(group&&next&&e.nextElementSibling===next&&e.matches('section,div')&&next.matches('section,div')&&
      (e.querySelector('h2,h3')||(e.innerText.trim()&&e.offsetHeight<140&&!next.innerText.trim()))&&
      !e.querySelector('a,button,input,img,video,h1')&&e.innerText.length<200&&
      e.offsetHeight<innerHeight*.55&&!next.querySelector('h1,h2')&&
      (next.querySelector('img,svg,video')||next.querySelectorAll('h3,h4,article').length>=2)){
      const wrap=document.createElement('section')
      wrap.dataset.groupedBands='true'
      e.before(wrap);wrap.append(e,next);e=wrap;i++
   }
   result.push(e)
 }
 return result.map(e=>{
//REPEATS
   return {path:path(e),tag:e.localName,height:e.offsetHeight,title:e.querySelector('h1,h2,h3')?.innerText||e.id||e.localName,groups}
 })
}
"""

DISCLOSURE = r"""function disclosure(row,recipe){
     if(!recipe||!row.matches('details'))return
     let moving=false
     row.querySelector('summary').addEventListener('click',async event=>{
       if(event.defaultPrevented||matchMedia('(prefers-reduced-motion: reduce)').matches)return
       const opening=!row.open
       const effects=recipe[opening?0:1]
       if(!effects?.length)return
       event.preventDefault()
       if(moving)return
       moving=true
       const before=row.offsetHeight
       row.open=opening
       const after=row.offsetHeight
       row.open=true
       const overflow=row.style.overflow
       row.style.overflow='hidden'
       const animations=effects.map(({child,frames,timing})=>{
         const target=child<0?row:row.children[child]
         if(frames[0].height)frames=[{height:before+'px'},{height:after+'px'}]
         return target?.animate(frames,timing)
       }).filter(Boolean)
       await Promise.allSettled(animations.map(a=>a.finished))
       row.open=opening
       animations.forEach(a=>a.cancel())
       row.style.overflow=overflow
       moving=false
     })
   }
"""

SKIN = r"""([html,sections,index])=>{
 const doc=new DOMParser().parseFromString(html,'text/html')
 const roots=sections.map(s=>doc.querySelector(s.path)), section=sections[index], root=roots[index]
 if(!root) throw Error('Missing '+section.path)
 const groups=section.groups.map(g=>g.members.map(q=>doc.querySelector(q)))
 root.setAttribute('data-export-root','')
 const controls=root.querySelector('button,input,video,canvas,[role=button]')
 const app=!!(doc.querySelector('main')&&controls&&doc.documentElement.innerHTML.includes('self.__next_f'))
 const scripts=[...doc.querySelectorAll('script[src]')].map(e=>e.dataset.archive)
 const body=root.cloneNode(true)
 roots.forEach((r,j)=>{if(j!==index)r?.remove()})
 doc.querySelectorAll('script[type="application/ld+json"],title,meta:not([charset],[name=viewport],[http-equiv]),link[rel=canonical],link[rel=alternate]').forEach(x=>x.remove())
 if(!app){
    doc.body.querySelectorAll('style').forEach(e=>doc.head.append(e))
    doc.querySelectorAll('script').forEach(e=>e.remove())
    let child=root
    while(child!==doc.body){
      const parent=child.parentNode
      for(const other of [...parent.children])if(other!==child)other.remove()
      child=parent
    }
 }
 const styles=[...doc.querySelectorAll('style')]
//FIELDS
 const shape=root.outerHTML
 root.replaceWith(doc.createComment('CHUNK'))
 const style=doc.createElement('style')
 if(index>1)style.textContent='body{background-image:none!important}'
 else if(index===1&&sections[0].tag==='header')style.textContent='body{background-position-y:-'+sections[0].height+'px}'
 doc.head.append(style)
 return {original:body.outerHTML,layout:'<!doctype html>\n'+doc.documentElement.outerHTML,shape,loops,values,assets,colors,app,scripts,repeat}
}
"""
SKIN=SKIN.replace('//FIELDS',BINDINGS)

def controller(source,shape):
    scripts=[base64.b64decode(x).decode() for x in re.findall(r'src="data:[^;]*javascript;base64,([^"]+)',source)]
    app=next((x for x in scripts if 'function setupHeroDemo(' in x),None)
    feed=next((x for x in scripts if 'function startSampleFeed(' in x),None)
    if not app or not feed:return ''
    js=app.split('function setupHeroDemo')[0].replace('siteHeader.toggleAttribute','siteHeader?.toggleAttribute')
    prefix=''
    if 'class="hero-demo"' in shape:js+=app[app.index('function setupHeroDemo'):]
    elif 'id="comparison"' in shape or 'id="sample-feed"' in shape:
        shared=feed[feed.index('const originalFeed ='):feed.index('setupFeedComparison(originalFeed, safeVideos);')]
        if 'id="comparison"' in shape:
            js+=feed[:feed.index('function startSampleFeed')]+shared+'setupFeedComparison(originalFeed, safeVideos);'
        else:
            start=source.index('<div class="video-feed original-feed"')
            end=source.index('</template>',source.index('id="next-videos"',start))+len('</template>')
            prefix='<template id="catalog">'+source[start:end]+'</template>'
            js+=feed[feed.index('function startSampleFeed'):feed.index('// The comparison and scrolling')]+shared.replace('document.querySelector','document.querySelector("#catalog").content.querySelector')+'startSampleFeed(safeVideos, originalFeed.querySelectorAll("[data-remove]"));'
    elif 'id="privacy-answer"' in shape:js+=feed[feed.index('const privacyAnswer ='):]
    elif 'site-header' not in shape:return ''
    vendor=next((x for x in scripts if 'globalThis.Lenis=' in x),'').split('//# sourceMappingURL')[0]
    return prefix+'<script>'+vendor+'\n;'+js+'</script>'

def split_records(stream):
    remaining=stream.encode()
    while remaining:
        key,remaining=remaining.split(b':',1)
        if remaining.startswith(b'T'):
            size,rest=remaining.split(b',',1)
            n=int(size[1:],16)
            yield key.decode(),size+b','+rest[:n]
            remaining=rest[n:]
        else:
            record,remaining=remaining.split(b'\n',1)
            yield key.decode(),record+b'\n'
def restrict(doc,index,count,tag):
    pattern=r'<script[^>]*>self\.__next_f\.push\((\[1,.*?\])\)</script>'
    found=re.findall(pattern,doc)
    if not found:return doc
    records=dict(split_records(''.join(json.loads(m)[1] for m in found)))
    def prune(x):
        if isinstance(x,list):
            if len(x)==4 and x[0]=='$' and isinstance(x[3],dict):
                if x[1] in ('header','footer') and tag!=x[1] and 'aria-level' not in x[3] and 'data-head' not in x[3]:return None
                if x[1]=='script' and x[3].get('type')=='application/ld+json':return None
                if x[1]=='main':
                    kids=x[3].get('children',[])
                    if isinstance(kids,list) and len(kids)>=count and all(isinstance(y,str) and y.startswith('$L') for y in kids[-count:]):
                        x[3]['children']=[k if isinstance(k,str) else None for k in kids[:-count]]+[y if i==index else None for i,y in enumerate(kids[-count:])]
            return [prune(y) for y in x]
        if isinstance(x,dict):return {k:prune(v) for k,v in x.items()}
        return x
    for k,v in records.items():
        if v.startswith((b'[',b'{')):
            obj=prune(json.loads(v))
            records[k]=json.dumps(obj,separators=(',',':'),ensure_ascii=False).encode()+b'\n'
    # Drop orphaned content, retaining the bootstrap, module and preload records.
    keep={'0'}|{k for k,v in records.items() if v.startswith((b'I',b'H',b':'))}
    todo=list(keep)
    while todo:
        key=todo.pop()
        for ref in re.findall(rb'\$(?:L|@)?([0-9a-f]+)',records.get(key,b'')):
            ref=ref.decode()
            if ref not in keep:keep.add(ref);todo.append(ref)
    stream=b''.join(k.encode()+b':'+(b'null\n' if k not in keep and v.startswith(b'["$","section"') else v) for k,v in records.items()).decode()
    script='<script>self.__next_f.push('+json.dumps([1,stream]).replace('<','\\u003c')+')</script>'
    parts=re.split(pattern,doc)
    return parts[0]+script+''.join(parts[2::2])

def sample(page,folder,sections):
    page.goto((folder/'page.html').resolve().as_uri())
    page.wait_for_timeout(900)
    result={}
    for i,section in enumerate(sections):
        details=page.locator(section['path']+' details').first
        if not details.count():continue
        effects=details.evaluate("""async el=>{
          if(el.open)return null
          const plan=[]
          for(let j=0;j<2;j++){
            el.querySelector('summary').click()
            await new Promise(requestAnimationFrame)
            const animations=el.getAnimations({subtree:true}).filter(a=>a.constructor===Animation &&
               (a.effect.target===el||a.effect.target.parentElement===el)&&a.effect.getTiming().iterations===1)
            if(!animations.length)return null
            plan.push(animations.map(a=>{
              const child=[...el.children].indexOf(a.effect.target)
              const frames=a.effect.getKeyframes().map(({computedOffset,...frame})=>frame)
              return {child,frames,timing:a.effect.getTiming()}
            }))
            await Promise.race([Promise.allSettled(animations.map(a=>a.finished)),new Promise(r=>setTimeout(r,2000))])
            await new Promise(requestAnimationFrame)
          }
          return plan
        }""")
        if effects:result[str(i)]=effects
    page.goto('about:blank')
    return result

def behavior(doc,key,folder):
    # Reuse capture-time native controllers if available; never execute page-level
    # startup code against missing global controls.
    helper=DISCLOSURE
    init='''
    for(const row of document.querySelectorAll('details'))disclosure(row,plan)
    if(document.querySelector('.reveal')){
      const watcher=new IntersectionObserver(entries=>{
        for(const entry of entries)if(entry.isIntersecting)entry.target.classList.add('is-in')
      })
      for(const node of document.querySelectorAll('.reveal'))watcher.observe(node)
    }
    '''
    return f'(()=>{{const plan={json.dumps(key)};\n{helper}\n{init}}})()' if key or '.reveal' in doc else ''

def compile_region(page,folder,index,source,sections,plans):
    sec=sections[index]
    chunk=page.evaluate('args=>('+SKIN+')([window.snapshot[0],...args])',[sections,index])
    app=chunk['app']
    doc=chunk['layout']
    if app:
        middle=[s for s in sections if s['tag'] not in ('header','footer')]
        doc=restrict(doc,middle.index(sec) if sec in middle else -1,len(middle),sec['tag'])
    output=folder/'chunks'/f'{index+1:02}'
    output.mkdir(exist_ok=True,parents=True)
    values=chunk['values']
    config=encode(values)
    (output/'values.json').write_text(config)
    (output/'structure.html').write_text(chunk['shape']+'\n'+''.join(f'\n<template data-repeat="{key}" data-variant="{i}">\n{variant}\n</template>\n' for key,variants in chunk['loops'].items() for i,variant in enumerate(variants)))
    palette=':root {\n'+''.join('  --extract-'+k+': '+v+';\n' for k,v in chunk['colors'].items())+'}\n'
    (output/'palette.css').write_text(palette)
    # No external dependencies in the runnable file. Keep editable data before base64 payloads.
    props='<script type="application/json" id="chunk-values">'+config+'</script>'
    params='<script type="application/json" id="chunk-layout">'+encode([chunk['shape'],chunk['loops']])+'</script>'
    early='<style id="chunk-palette">'+palette+'</style>'+params+props
    doc=doc.replace('<head>', '<head>'+early,1)
    if 'id="chunk-values"' not in doc:raise ValueError('head missing')
    render=RENDER
    widget="""<script>(()=>{\n"""+render+'''
    const data=JSON.parse(document.getElementById('chunk-values').textContent)
    const [shape,patterns]=JSON.parse(document.getElementById('chunk-layout').textContent)
    const html=render(data,shape,patterns,'''+json.dumps(chunk['assets']).replace('<',r'\u003c')+''')
    document.write(html)
    })()</script>'''
    if app:
        # Hydrate the selected component with untouched SSR markup. Apply only
        # changed fields after mount, keeping its event-bearing elements alive.
        widget=widget.replace('document.write(html)',"""
        const original=JSON.parse(document.getElementById('chunk-defaults').textContent)
        if(JSON.stringify(data)===JSON.stringify(original))return
        const base=render(original,shape,patterns,assetsForEdit)
        const parse=s=>{const t=document.createElement('template');t.innerHTML=s;return t.content.firstElementChild}
        const before=parse(base),after=parse(html)
        function patch(node,prev,next){
          if(!node||!prev||!next)return
          if(prev.nodeType===3&&prev.data!==next.data&&node.nodeType===3)node.data=next.data
          if(prev.nodeType!==1||next.nodeType!==1||node.nodeType!==1)return
          for(const attr of next.attributes)if(prev.getAttribute(attr.name)!==attr.value)node.setAttribute(attr.name,attr.value)
          if(prev.children.length&&!next.children.length&&next.childNodes.length<=1){
            node.textContent=next.textContent
            return
          }
          if(prev.children.length!==next.children.length){
            while(node.children.length>next.children.length)node.lastElementChild.remove()
            for(let j=node.children.length;j<next.children.length;j++)node.append(next.children[j].cloneNode(true))
          }
          for(let j=0;j<prev.childNodes.length;j++)patch(node.childNodes[j],prev.childNodes[j],next.childNodes[j])
        }
        window.addEventListener('load',()=>setTimeout(()=>patch(document.querySelector(before.localName),before,after),650))
        """).replace('const html=render(data,shape,patterns,','let assetsForEdit;const html=render(data,shape,patterns,assetsForEdit=')
        doc=doc.replace('<!--CHUNK-->',chunk['original'])
        widget='<script type="application/json" id="chunk-defaults">'+config+'</script>'+widget
        doc=doc.replace('</body>',widget+'</body>')
    else:
        doc=doc.replace('<!--CHUNK-->',widget)
    tail=''
    if not app:
        tail='<script>'+behavior(doc,plans.get(str(index)),folder)+'</script>'
        if 'data-slot="accordion-trigger"' in chunk['shape'] or 'accordion-trigger' in str(chunk['loops']):
            tail+='<script>'+ACCORDION+'</script>'
        tail+=controller(source,chunk['shape'])
        tail+='<script>'+ENTRANCES+'</script>'
        selectors=plans.get('reveal',[])
        if selectors:
            tail+='<script>if(!matchMedia("(prefers-reduced-motion: reduce)").matches)for(const e of document.querySelectorAll('+json.dumps(','.join(selectors))+'))e.classList.add("reveal","is-in")</script>'
    if (folder/'rendered.html').exists():
        track=json.loads((folder/'tracks.json').read_text())[index]
        if track.get('events'):
            tail+='''<script>(()=>{
            const frames='''+encode(track['events'])+'''
            const nodes=new Map([...document.querySelectorAll('[data-track]')].map(e=>[+e.dataset.track,e]))
            const initial=new Map()
            function apply(batch){
              for(const [id,key,value] of batch){
                const e=nodes.get(id)
                if(!e)continue
                if(!initial.has(id+key))initial.set(id+key,[id,key,e.getAttribute(key)])
                if(value===null)e.removeAttribute(key)
                else e.setAttribute(key,value)
              }
            }
            let start=performance.now(),i=0
            function tick(now){
              while(i<frames.length&&frames[i][0]<=now-start)apply(frames[i++][1])
              if(i===frames.length&&now-start>frames.at(-1)[0]+100){apply(initial.values());start=now;i=0}
              requestAnimationFrame(tick)
            }
            requestAnimationFrame(tick)
            })()</script>'''
    if (folder/'icons.svg').exists():
        sprite=(folder/'icons.svg').read_text()
        if (folder/'sprite-path.txt').exists():
            doc=doc.replace((folder/'sprite-path.txt').read_text()+'#','/icons.svg#')
        ids=set(re.findall(r'href=\\?"/icons.svg#([\w-]+)',doc))
        sprite=re.sub(r'<symbol\b[^>]*>.*?</symbol>',lambda m:m[0] if any('id="'+k+'"' in m[0] for k in ids) else '',sprite,flags=re.S)
        doc=doc.replace('/icons.svg#','#')
        tail+=sprite
    doc=doc.replace('</body>',tail+'</body>')
    if (folder/'icons.svg').exists():
        layout=output/'structure.html'
        sprite_path=(folder/'sprite-path.txt').read_text() if (folder/'sprite-path.txt').exists() else '/icons.svg'
        layout.write_text(layout.read_text().replace(sprite_path+'#','#'))
    extract_sources(output,doc)
    build(output)
    if 'questions' in values and not app:
        # Publish a separate empty-content starting point. Leave the fidelity copy intact.
        neutral=dict(heading='Frequently asked questions',questions=[
            dict(question=f'Question {j+1}',answer='Replace this answer with your own text.',open=False,id='') for j in range(3)])
        blank=doc.replace(props,props.replace(config,encode(neutral)))
        (output/'starter.html').write_text(blank)

    return dict(number=index+1,tag=sec['tag'],title=sec['title'],nativeApp=app,lists={k:len(values[k]) for k in chunk['repeat']})

def generate(b,folder):
    sections=json.loads((folder/'sections.json').read_text())
    source=(folder/'page.html').read_text()
    if not re.search(r'<main\b',source,re.I):
        source=re.sub(r'<script\b[^>]*>.*?</script>','',source,flags=re.S)
        attrs=folder/'root.json'
        if attrs.exists():
            source=re.sub(r'<html\b[^>]*>',lambda m:json.loads(attrs.read_text()),source,count=1)
    rendered=folder/'rendered.html'
    if rendered.exists():source=rendered.read_text()
    page=b.new_page(offline=True)
    plans=sample(page,folder,sections) if '<details' in source else {}
    if '<main' in source:page.goto((folder/'page.html').resolve().as_uri())
    page.wait_for_timeout(900)
    plans['reveal']=page.evaluate('''()=>[...new Set([...document.querySelectorAll('.reveal')].map(e=>{
        const c=Array.from(e.classList).find(x=>!['reveal','is-in'].includes(x))
        return c?'.'+CSS.escape(c):e.localName
    }))]''')
    page.goto('about:blank')
    page.evaluate('s=>{window.snapshot=[s]}',source)
    manifest=[]
    for i in range(len(sections)):
        entry=compile_region(page,folder,i,source,sections,plans)
        print(folder.name,i+1,entry['nativeApp'],entry['lists'])
        manifest.append(entry)
    (folder/'chunks'/'manifest.json').write_text(encode(manifest))
    page.close()
if __name__=='__main__':
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        for arg in sys.argv[1:]:generate(browser,Path(arg))
