"""Interaction and layout comparisons for semantic sections."""
from pathlib import Path
import asyncio,json,sys
from playwright.async_api import async_playwright
here=Path(__file__).parent
async def inspect(page,s):
    root=page.locator(s['path'])
    await root.wait_for(state='visible',timeout=4500)
    result=await root.evaluate(PROBE)
    for i,control in enumerate(await root.locator('button[aria-expanded],button[aria-pressed],button[role=switch],input[type=range],label:has(input[type=checkbox])').all()):
        if not await control.is_visible() or not await control.is_enabled():continue
        await control.evaluate('e=>e.scrollIntoView({block:"center",behavior:"instant"})')
        states=[]
        if await control.evaluate('e=>e.type==="range"'):
            await control.focus()
            for key in ['Home','End','ArrowLeft']:
                await control.press(key)
                states.append(await control.input_value())
        else:
            for step in range(2):
                close=root.locator('[role=dialog]:visible button[aria-label*="Close" i]:visible')
                action=close.first if step and await close.count() else control
                watching=await control.evaluate("""e=>{
                  const panel=document.getElementById(e.getAttribute('aria-controls'))||e.closest('[data-slot=accordion-item]')?.querySelector('[role=region]')
                  if(!panel)return false
                  const sizes=new Set([panel.offsetHeight]),motion=new Set()
                  const record=event=>{
                    if(event.target===panel)motion.add(Math.round(event.elapsedTime*1000))
                  }
                  panel.addEventListener('transitionend',record)
                  e.addEventListener('click',()=>{
                    e.__sample=new Promise(resolve=>{
                      const start=performance.now()
                      function tick(){
                        sizes.add(panel.offsetHeight)
                        for(const a of panel.getAnimations())motion.add(a.effect.getTiming().duration)
                        if(performance.now()-start<500)return requestAnimationFrame(tick)
                        panel.removeEventListener('transitionend',record)
                        resolve([panel.offsetHeight,sizes.size>2,[...motion].sort(),getComputedStyle(panel).visibility,e.closest('[data-slot=accordion]')?.querySelectorAll('[aria-expanded=true]').length])
                      }
                      tick()
                    })
                  },{once:true,capture:true})
                  return true
                }""") if action is control else False
                await action.click(timeout=3200)
                if watching:states.append(await control.evaluate('e=>e.__sample'))
                else:await page.wait_for_timeout(320)
                states.append(await control.evaluate("""e=>[e.ariaExpanded,e.ariaPressed,e.ariaChecked,e.querySelector('input')?.checked,e.innerText]"""))
        result['toggle'+str(i)]=states
    anchor=root.locator('a[href]:visible').first
    if await anchor.count():
        await anchor.evaluate('e=>e.scrollIntoView({block:"center",inline:"center",behavior:"instant"})')
        # Carousels can move the first link offscreen. Aim at a hit-tested link.
        result['hover']='unverified'
        for attempt in range(3):
            point=await root.evaluate("""e=>{
              const links=[...e.querySelectorAll('a[href]')]
              for(const [i,a] of links.entries()){
                const r=a.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2
                if(r.width&&r.height&&a.contains(document.elementFromPoint(x,y)))return [i,x,y]
              }
            }""")
            if not point:continue
            i,x,y=point
            await page.mouse.move(x,y)
            await page.wait_for_timeout(200)
            hovered=await root.locator('a[href]').nth(i).evaluate("""e=>e.matches(':hover')?
              [getComputedStyle(e).color,getComputedStyle(e).textDecorationLine,getComputedStyle(e).backgroundColor]:null""")
            if hovered:
                result['hover']=hovered
                break
    await page.mouse.move(1,1)
    return result

async def compare(b,folder,width,kind):
    sections=json.loads((folder/'sections.json').read_text())
    live=kind=='live'
    p=await b.new_page(offline=not live,viewport=dict(width=width,height=862))
    errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)[:120]))
    data=[]
    for i,s in enumerate(sections):
        if i==0 or kind=='single':
            path=folder/(f'{i+1:02}.html' if kind=='single' else kind+'.html')
            await p.goto((folder/'url.txt').read_text() if live else path.resolve().as_uri(),wait_until='domcontentloaded',timeout=150000)
            await p.evaluate('document.fonts.ready')
            await p.wait_for_timeout(800)
        try:
            row=await inspect(p,s)
            if kind=='single' and width==1512:
                await p.evaluate('scrollTo({top:0,behavior:"instant"})')
                await p.wait_for_timeout(200)
                await p.screenshot(path=folder/f'{i+1:02}.jpg',full_page=True,quality=82)
            data.append(row)
        except Exception as e:
            errors.append([i,str(e)[:180]])
            data.append({})
    await p.close()
    return dict(sections=data,errors=errors)

PROBE = r"""async root=>{
 const wait=ms=>new Promise(r=>setTimeout(r,ms)),frame=()=>new Promise(requestAnimationFrame)
 const visible=e=>e.offsetWidth&&e.offsetHeight
 const center=async e=>{e.scrollIntoView({block:'center',behavior:'instant'});await wait(80)}
 await center(root)
 // Finish finite entry transitions before comparing interaction-specific motion.
 const finite=root.getAnimations({subtree:true}).filter(a=>a.effect.getTiming().iterations===1&&a.effect.getComputedTiming().endTime<2500)
 await Promise.race([Promise.allSettled(finite.map(a=>a.finished)),wait(2500)])
 await frame()
 const all=[root,...root.querySelectorAll('*')].filter(e=>e instanceof HTMLElement&&visible(e))
 const samples=all.filter(e=>e.matches('h1,h2,h3,button,summary,details,a,table,tbody tr,article,nav,img,input,p')).filter(e=>!e.closest('[style*="translate3d"]'))
 const styles=e=>{
   const s=getComputedStyle(e)
   return [e.localName,e.offsetWidth,e.offsetHeight,s.fontFamily,s.fontSize,s.fontWeight,s.lineHeight,s.color,s.backgroundColor,s.borderRadius,s.transitionDuration,s.animationName]
 }
 const results={box:styles(root),nodes:samples.map(styles),headings:all.filter(e=>e.matches('h1,h2,h3,summary')).map(e=>e.innerText)}
 // Compare presence of motion, not the current frame or animation progress.
 const changes=new Set()
 const observer=new MutationObserver(records=>records.forEach(m=>changes.add(m.type)))
 observer.observe(root,{attributes:true,subtree:true,childList:true,attributeFilter:['style','transform','opacity','d']})
 await wait(850)
 observer.disconnect()
 results.motion=!!changes.size||root.getAnimations({subtree:true}).some(a=>a.playState==='running')
 const layers=all.filter(e=>e.style.opacity!==''&&e.offsetWidth>50)
 if(layers.length>3)results.hasPaintedLayer=layers.some(e=>e.checkVisibility({opacityProperty:true,visibilityProperty:true}))
 results.player=[...root.querySelectorAll('video')].some(v=>visible(v)&&!v.paused)
 results.broken=[...root.querySelectorAll('img')].filter(e=>visible(e)&&e.complete&&!e.naturalWidth).map(e=>e.alt)
 const details=[...root.querySelectorAll('details')].filter(visible)
 for(const [i,e] of details.entries()){
   await center(e)
   const states=[],initial=e.open
   for(let j=0;j<2;j++){
     await frame()
     const sizes=[e.offsetHeight],t=performance.now()
     e.querySelector('summary').click()
     const css=getComputedStyle(e,'::details-content')
     const duration=css.transitionDuration
     const timings=new Set()
     do{
       await frame();sizes.push(e.offsetHeight)
       for(const anim of e.getAnimations({subtree:true})){
         const effect=anim.effect.getTiming()
         if(effect.iterations!==Infinity)timings.add([effect.duration,effect.easing].join('/'))
       }
     }while(performance.now()-t<2200&&(performance.now()-t<460||e.open!==(j===0?!initial:initial)||new Set(sizes.slice(-4)).size>1||e.getAnimations({subtree:true}).some(a=>a.playState==='running'&&a.effect.getTiming().iterations!==Infinity)))
     states.push([e.open,sizes[0],sizes.at(-1),duration,css.transitionTimingFunction,new Set(sizes).size>2,[...timings].sort()])
   }
   results['disclosure'+i]=states
 }
 return results
}
"""

async def reference(folder):
    async with async_playwright() as pw:
        b=await pw.chromium.launch()
        async def live_width(w):
            got=await compare(b,folder,w,'live')
            print(w,got['errors'])
            (folder/f'reference-{w}.json').write_text(json.dumps(got))
        await asyncio.gather(live_width(1512),live_width(390))

async def inspect_one(p,folder,s,i,w):
    file=folder/'chunks'/f'{i+1:02}'/'index.html'
    issues=[]
    def error(e):issues.append(str(e)[:100])
    p.on('pageerror',error)
    await p.goto(file.resolve().as_uri(),wait_until='domcontentloaded')
    await p.evaluate('document.fonts.ready')
    await p.wait_for_timeout(950)
    actual=await p.evaluate("Array.from(document.querySelectorAll('header:not(main header),main>section,footer:not(main footer)'),x=>x.localName)")
    if await p.locator('[data-export-root]').count()!=1 and actual!=[s['tag']]:issues.append(str(actual))
    try:
        row=await inspect(p,dict(path='[data-export-root]' if await p.locator('[data-export-root]').count() else s['tag']))
        if w==1512:
            await p.evaluate('scrollTo({top:0,behavior:"instant"})')
            await p.wait_for_timeout(300)
            await p.screenshot(path=file.parent/'preview.jpg',quality=84,full_page=True,timeout=6000)
    except Exception as e:
        issues.append(str(e)[:135])
        row={}
    p.remove_listener('pageerror',error)
    return dict(result=row,errors=issues)

async def run(folder,b,width,only):
    src=json.loads((folder/'sections.json').read_text())
    path=folder/f'chunks/test-{width}.json'
    report=json.loads(path.read_text()) if only and path.exists() else {}
    p=await b.new_page(offline=True,viewport=dict(width=width,height=862))
    p.set_default_timeout(3700)
    refs=folder/f'verify-{width}.json'
    if refs.exists() and not (folder/f'reference-{width}.json').exists():ref=json.loads(refs.read_text())['live']['sections']
    elif (folder/f'reference-{width}.json').exists():ref=json.loads((folder/f'reference-{width}.json').read_text())['sections']
    else:ref=None
    for i,s in enumerate(src):
        if only and i+1 not in only:continue
        row=await inspect_one(p,folder,s,i,width)
        if not ref or i>=len(ref) or not ref[i]:row['errors'].append('Missing live comparison')
        else:
            row['diff']=[k for k in sorted(ref[i].keys()|row['result'].keys()) if row['result'].get(k)!=ref[i].get(k)]
            if row['result'].get('hover')=='unverified':row['errors'].append('Hover unverified')
            if row['result'].get('broken'):row['errors'].append('Broken images')
        if row.get('diff') or row['errors']:print(folder.name,width,i+1,row.get('diff'),row['errors'][:2],flush=True)
        report[str(i+1)]=row
        path.write_text(json.dumps(report,indent=1))
    print(folder.name,width,'done',flush=True)
    await p.close()
async def main(folders,only=()):
    async with async_playwright() as pw:
        b=await pw.chromium.launch()
        for folder in folders:await asyncio.gather(*(run(folder,b,width,only) for width in [1512,390]))
        await b.close()
if __name__=='__main__':asyncio.run(main([Path(f) for f in sys.argv[1:] if not f.isdigit()],[int(f) for f in sys.argv[1:] if f.isdigit()]))
