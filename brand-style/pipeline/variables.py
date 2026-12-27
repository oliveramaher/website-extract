"""Build standalone sections from editable inputs, without a browser or recapture."""
import argparse, gzip, json, re
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


REPEATS = r"""   const groups=[]
   for(const parent of [e,...e.querySelectorAll('*')]){
     const types=new Map()
     for(const child of parent.children){
       if(!child.offsetHeight||child.closest('svg'))continue
       const signature=child.localName+'('+[...child.children].map(c=>c.localName).join(',')+')'
       if(!types.has(signature))types.set(signature,[])
       types.get(signature).push(child)
     }
     for(const [shape,items] of types){
       if(items.length<2||!items.every(x=>x.textContent.trim()))continue
       if(items.length===2&&!items[0].children.length&&!items[0].matches('a,button,li'))continue
       groups.push({shape,count:items.length,parent:path(parent),members:items.map(path),sample:items[0].innerText.trim().slice(0,55)})
     }
   }
"""

BINDINGS = r""" const colors={}, names=new Map()
 for(const style of styles){
   if(!app)style.removeAttribute('data-archive')
   style.textContent=style.textContent.replace(/([\w-]+\s*:\s*)([^;{}]+)/g,(rule,prop,v)=>{
     if(/url\(|@|selector\(/i.test(v))return rule
     return prop+v.replace(/#[a-f\d]{3,8}\b/gi,color=>{
       if(![4,5,7,9].includes(color.length))return color
       if(!names.has(color))names.set(color,'shade'+names.size)
       const key=names.get(color)
       colors[key]=color
       return 'var(--extract-'+key+')'
     })
   })
 }
 const values={},assets={},loops={},repeat=[],used=new Set()
 const token=(key)=>'{{'+key+'}}'
 function field(obj,label,value){
    let key=label,j=1
    while(key in obj)key=label+(++j)
    obj[key]=value
    return token(key)
 }
 const grouped=new WeakSet()
 function copyField(el,item,key){
   const fragment=el.cloneNode(true)
   for(const br of fragment.querySelectorAll('br'))br.replaceWith('\n')
   const art='picture,img,svg'
   fragment.querySelectorAll(art).forEach(n=>n.remove())
   const text=fragment.textContent.trim().replace(/[ \t]+/g,' ').replace(/ *\n */g,'\n')
   if(!text)return
   item[key]=text
   // Replay captured markup only for the unchanged plain-text value.
   let edited=null
   if(el.querySelector(art)){
     const shell=el.cloneNode(true)
     // Keep the decorative asset and its layout ancestors when replacing copy.
     for(const child of [...shell.querySelectorAll('*')].reverse()){
       if(!child.closest(art)&&!child.querySelector(art))child.remove()
     }
     for(const n of [shell,...shell.querySelectorAll('*')]){
       if(!n.closest(art))for(const t of [...n.childNodes])if(t.nodeType===3)t.remove()
     }
     edited=shell.innerHTML
   }
   const id=(assets.originalCopy??=[]).push([text,el.innerHTML,edited])-1
   el.textContent='{{'+key+':'+id+'}}'
   grouped.add(el)
 }
 function faqFields(row,item){
   const trigger=row.querySelector(':scope > summary,[data-slot=accordion-trigger]')
   const panel=row.querySelector('[data-slot=accordion-content]')||
     (row.matches('details')&&row.children.length===2?row.lastElementChild:null)
   if(!trigger||!panel)return
   let q=trigger,a=panel
   while(q.querySelector('svg,img,[aria-hidden=true]')){
     const parts=[...q.children].filter(e=>!e.matches('svg,img,[aria-hidden=true]')&&e.textContent.trim())
     if(parts.length!==1||parts[0].textContent.trim()!==q.textContent.trim())break
     q=parts[0]
   }
   if(!q.querySelector('svg,img,[aria-hidden=true]'))copyField(q,item,'question')
   // Keep the panel's clipping and typography wrappers outside the answer.
   if(a.matches('[data-slot=accordion-content]')&&a.firstElementChild?.children.length===1&&
      a.firstElementChild.firstElementChild.textContent.trim()===a.textContent.trim())
     a=a.firstElementChild.firstElementChild
   else while(a.children.length===1&&a.firstElementChild.matches('div,p')&&
         a.textContent.trim()===a.firstElementChild.textContent.trim())a=a.firstElementChild
   if(!a.querySelector('script,style,button,input,video,iframe'))copyField(a,item,'answer')
 }
 // Group a sentence across inline markup. Keep controls, icons, and list items separate.
 function prose(el){
   if(!el.matches('p,h1,h2,h3,h4,h5,h6,span,div,article,section,blockquote,figcaption,label,li,td,th,a,button,summary,small,dt,dd'))return false
   if(!el.textContent.trim()||el.innerHTML.includes('<!--repeat-'))return false
   if(!el.children.length)return [...el.childNodes].filter(n=>n.nodeType===3&&n.data.trim()).length>1
   if(el.matches('h1,h2,h3,h4,h5,h6,p')&&el.querySelector('picture,img,svg')&&
      !el.querySelector('button,input,[role=button],[data-track],script,style')&&
      [...el.querySelectorAll('*')].every(n=>n.closest('picture,img,svg')||n.matches('span,a,b,strong,em,i,br,small,mark')))return true
   if(el.querySelector('[aria-hidden=true],[role=button],[data-track],[hidden],[tabindex]'))return false
   if(el.querySelector(':not(span,a,strong,em,b,i,u,s,small,sub,sup,mark,br,code,abbr,time,wbr,del,ins)'))return false
   // Adjacent label/value pairs can be separated visually by block CSS only.
   if(el.matches('div,li,td,th')&&[...el.children].some(c=>
      /[a-z0-9]$/i.test(c.textContent)&&/^[a-z0-9]/i.test(c.nextSibling?.textContent||'')))return false
   const words=[...el.childNodes].some(n=>n.nodeType===3&&n.data.trim())
   if(!words&&el.querySelector('a')&&(!el.matches('p,h1,h2,h3,h4,h5,h6,blockquote,figcaption,td,th')||
       [...el.children].every(c=>c.matches('a,br'))&&el.querySelectorAll('a').length>1))return false
   return words||el.matches('p,h1,h2,h3,h4,h5,h6,blockquote,figcaption,td,th,a,button,summary')||
     !!el.querySelector('strong,em,b,i,u,mark')
 }
 function bind(el,obj){
   if(grouped.has(el))return
   if(el.matches('script,style,noscript'))return
   if(el.matches('template')){for(const child of el.content.children)bind(child,obj)}
   for(const attr of ['href','alt','title','placeholder','aria-label','src','srcset','poster','xlink:href']){
     if(!el.hasAttribute(attr))continue
     const val=el.getAttribute(attr)
     if(!val||el.localName==='use')continue
     el.setAttribute(attr,field(val.includes('data:')?assets:obj,attr.replace(/[:-]/g,'_'),val))
   }
   if(prose(el)){
     const label=el.matches('h1,h2,h3,h4,h5,h6')?'heading':el.matches('a')?'link':el.matches('button')?'button':'text'
     let key=label,j=1
     while(key in obj)key=label+(++j)
     copyField(el,obj,key)
     return
   }
   for(const n of el.childNodes){
     if(n.nodeType===1)bind(n,obj)
     if(n.nodeType!==3||!n.data.trim())continue
     const label=el.localName
     const key=label==='summary'?'question':label==='p'&&el.closest('details')?'answer':/^h[1-6]$/.test(label)?'heading':label==='a'?'link':label==='button'?'button':'text'
     n.data=n.data.replace(n.data.trim(),()=>field(obj,key,n.data.trim()))
   }
 }
 // Compare bound DOM trees. Only factor out attributes if one skeleton
 // reproduces every row. The positional metadata stays out of editable copy.
 function compact(key,trees){
   const slots=trees.map(()=>({attrs:[],copy:{},icons:[]}))
   for(const [i,t] of trees.entries()){
     for(const icon of t.querySelectorAll('svg.icon,img[alt=""]')){
       if(icon.closest('picture')||icon.hasAttribute('data-track'))continue
       const id=slots[i].icons.push(icon.outerHTML)-1
       icon.replaceWith(doc.createComment('row-icon-'+id))
     }
   }
   const nodes=trees.map(t=>[t,...t.querySelectorAll('*')])
   if(nodes.some(list=>list.length!==nodes[0].length))return
   for(let j=0;j<nodes[0].length;j++){
     const peers=nodes.map(list=>list[j])
     if(peers.some(n=>n.localName!==peers[0].localName))return
     const attrs=new Set(peers.flatMap(n=>n.getAttributeNames()))
     for(const attr of attrs){
       const vals=peers.map(n=>n.getAttribute(attr))
       if(vals.every(v=>v===vals[0]))continue
       if(!['class','style','id','aria-controls','aria-labelledby','aria-expanded','aria-current','data-state'].includes(attr)||
          vals.some(v=>v?.includes('{{')))return
       // Keep shared styling in the reference markup, including responsive classes.
       if(attr==='class'&&vals.every(Boolean)){
         const shortest=vals.reduce((a,b)=>a.length<=b.length?a:b)
         if(vals.every(v=>v===shortest||v.startsWith(shortest+' '))){
           peers.forEach((n,i)=>{
             const slot=slots[i].attrs.push(vals[i].slice(shortest.length).replaceAll('&','&amp;').replaceAll('"','&quot;'))-1
             n.setAttribute(attr,shortest+'{{rowClass:'+slot+'}}')
           })
           continue
         }
       }
       peers.forEach((n,i)=>{
         const slot=slots[i].attrs.push(vals[i]===null?'':attr+'="'+vals[i].replaceAll('&','&amp;').replaceAll('"','&quot;')+'"')-1
         n.removeAttribute(attr)
         n.setAttribute('data-row-slot-'+slot,'')
       })
     }
   }
   const markup=trees.map((tree,i)=>tree.outerHTML.replace(/\{\{(?!rowClass:)(\w+):(\d+)\}\}/g,(_,name,id)=>{
     slots[i].copy[name]=Number(id)
     return '{{'+name+'}}'
   }))
   if(!markup.every(x=>x===markup[0]))return
   if(slots[0].icons.length||slots[0].attrs.length||Object.keys(slots[0].copy).length)(assets.rowSlots??={})[key]=slots
   return markup[0]
 }
 for(let rows of groups){
   if(rows.some(r=>!r||!root.contains(r)||[...used].some(x=>x.contains(r)||r.contains(x))))continue
   if(!rows[0].matches('details,li,tr,a,article')&&!(rows.length>=3&&rows[0].matches('div')&&rows[0].children.length>=2))continue
   if(rows.some((r,i)=>i&&r.previousElementSibling!==rows[i-1]))continue
   if(rows.some(r=>r.querySelector('button:not([data-slot=accordion-trigger]),input,template,video,script')))continue
   if(rows.length>=4&&rows[0].children[0]?.textContent.trim()===''&&rows[1].children[0]?.textContent.trim())rows=rows.slice(1)
   const kind=rows[0].localName
   let key=({details:'questions',li:'items',tr:'rows',a:'links',article:'cards'})[kind]||'rows'
   if(loops[key])key+=Object.keys(loops).length
   const variants=[],records=[],trees=[]
   for(const r of rows){
      const row=r.cloneNode(true),item={}
      if(kind==='details'){
        item.open=row.hasAttribute('open')
        item.id=row.id
        row.removeAttribute('open');row.removeAttribute('id')
      }
      if(kind==="details"||row.matches("[data-slot=accordion-item]"))faqFields(row,item)
      bind(row,item)
      trees.push(row)
      const shape=row.outerHTML
      if(!variants.includes(shape))variants.push(shape)
      item.variant=variants.indexOf(shape)
      records.push(item)
   }
   if(variants.length>1){
     const shared=compact(key,trees)
     if(shared)variants.splice(0,variants.length,shared)
   }
   if(variants.length===rows.length&&rows.length<3)continue
   if(variants.length===1)records.forEach(item=>delete item.variant)
   const marker=doc.createComment('repeat-'+key)
   rows[0].before(marker)
   rows.forEach(r=>{used.add(r);r.remove()})
   loops[key]=variants
   values[key]=records
   repeat.push(key)
 }
 bind(root,values)
"""

RENDER = r"""// All content enters via escaped fields. The skeleton and variants are the layout.
function render(data,shape,patterns,assets){
 const escape=value=>String(value??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]))
 function fill(template,item,slot){
   return template.replace(/\{\{(\w+)(?::(\d+))?\}\}/g,(_,name,id)=>{
     const value=item[name]??assets[name],original=assets.originalCopy?.[id??slot?.copy[name]]
     return original&&value===original[0]?original[1]:escape(value)+(original?.[2]??'')
   })
 }
 let html=fill(shape,data)
 for(const [name,variants] of Object.entries(patterns)){
   const rows=[]
   for(const item of data[name]){
     const slots=assets.rowSlots?.[name],slot=slots?.[rows.length]??slots?.at(-1)
     let pattern=variants[item.variant??0]
     if(slot)pattern=pattern.replace(/<!--row-icon-(\d+)-->/g,(_,i)=>slot.icons[i]).replace(/\{\{rowClass:(\d+)\}\}/g,(_,i)=>slot.attrs[i]).replace(/data-row-slot-(\d+)=""/g,(_,i)=>slot.attrs[i])
     if(slots&&rows.length>=slots.length){
       // A newly appended row cannot share its source row's ARIA targets.
       const ids=new Map([...pattern.matchAll(/\sid="([^"]+)"/g)].map(m=>[m[1],m[1]+'-copy-'+rows.length]))
       pattern=pattern.replace(/\s(id|aria-labelledby|aria-controls|for)="([^"]+)"/g,(_,attr,v)=>
         ' '+attr+'="'+v.split(' ').map(id=>ids.get(id)??id).join(' ')+'"')
     }
     let markup=fill(pattern,item,slot)
     if(markup.startsWith('<details'))markup=markup.replace('<details','<details'+(item.open?' open':'')+(item.id?' id="'+escape(item.id)+'"':''))
     rows.push(markup)
   }
   html=html.replace('<!--repeat-'+name+'-->',()=>rows.join('\n'))
 }
 return html
}
"""

ROOT = Path(__file__).resolve().parents[1] / 'output/shared'
BLOCK = re.compile(r'\n<template data-repeat="(\w+)" data-variant="(\d+)">\n')
SLOT = re.compile(r'<!--source:(values|layout|palette)-->')

def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2).replace('<',r'\u003c')

def structure(text):
    blocks = list(BLOCK.finditer(text))
    shape = text[:blocks[0].start() if blocks else None].removesuffix('\n')
    patterns = {}
    for i, block in enumerate(blocks):
        name, variant = block.groups()
        end = blocks[i+1].start() if i+1 < len(blocks) else len(text)
        body, close, rest = text[block.end():end].rpartition('\n</template>')
        options = patterns.setdefault(name, [])
        if not close or rest.strip() or int(variant) != len(options):
            raise ValueError(f'Invalid template for {name} variant {variant}')
        options.append(body)
    return [shape, patterns]

def render(folder, shell=None):
    if shell is None:
        shell = gzip.decompress((folder/'runtime.html.gz').read_bytes()).decode()
    data = json.loads((folder/'values.json').read_text())
    layout = structure((folder/'structure.html').read_text())
    palette = (folder/'palette.css').read_text()
    if '</style' in palette.lower() or not isinstance(data, dict):
        raise ValueError('Expected CSS declarations and a JSON object')
    for key, patterns in layout[1].items():
        if not isinstance(data.get(key),list):
            raise ValueError(f'{key} must be an array')
        for row in data[key]:
            variant = row.get('variant',0) if isinstance(row,dict) else None
            if type(variant) is not int or not 0 <= variant < len(patterns):
                raise ValueError(f'Invalid row or variant in {key}')
    parts = dict(values=encode(data), layout=encode(layout), palette=palette)
    return SLOT.sub(lambda m:parts[m[1]],shell)

def extract_sources(folder, document):
    """Remove only the three editable blocks, retaining native hydration baselines."""
    shell = document
    for name, tag in [('palette','style'),('layout','script'),('values','script')]:
        start = shell.index(f'id="chunk-{name}">')+len(f'id="chunk-{name}">')
        end = shell.index(f'</{tag}>',start)
        shell = shell[:start]+'<!--source:'+name+'-->'+shell[end:]
    if render(folder, shell) != document:
        raise ValueError(f'{folder}: external inputs did not reproduce the original')
    (folder/'runtime.html.gz').write_bytes(gzip.compress(shell.encode(),compresslevel=2,mtime=0))

def build(folder):
    doc = render(folder)
    temp = folder/'index.html.tmp'
    temp.write_text(doc)
    temp.replace(folder/'index.html')

def serve(folders, port):
    routes = {'/'+f.parent.parent.name+'/'+f.name:f for f in folders}
    class Preview(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path=='/':
                body=''.join(f'<p><a href="{r}">{r}</a></p>' for r in sorted(routes))
            elif self.path in routes:
                try:body=render(routes[self.path])
                except (ValueError,OSError) as exc:
                    self.send_error(422,explain=str(exc))
                    return
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type','text/html; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            self.wfile.write(body.encode())
    ThreadingHTTPServer(('127.0.0.1',port),Preview).serve_forever()

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('folders',type=Path,nargs='*')
    cli.add_argument('--serve',type=int,metavar='PORT')
    args=cli.parse_args()
    folders=args.folders or sorted(p.parent for p in ROOT.glob('*/chunks/*/runtime.html.gz'))
    if not folders:cli.error('No extracted sections found')
    if args.serve:serve(folders,args.serve)
    else:
        for folder in folders:build(folder)
        print(f'Built {len(folders)} standalone sections')
