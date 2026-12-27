// Runs only after the reference image is saved. No page interactions or storage edits.
({selectors,scrollOnly=false,extra=false}) => {
  const removed=[], observed=new Map(), animations=new Map();
  const styles=e=>getComputedStyle(e);
  const label=e=>e.localName+(e.id?'#'+e.id:'.'+[...e.classList].slice(0,2).join('.'));
  const popup='[id$=fundraiser-banner],dialog,[role=dialog],[role=alertdialog],[aria-modal=true],[popover],.overlay-banner,#onetrust-consent-sdk,#cookie-law-info-bar,.cc-window,[data-radix-portal]';
  function hide(){
    const extra=selectors.length?', '+selectors.join(', '):'';
    for (const el of document.body.querySelectorAll('*')) {
      if(!el.getClientRects().length)continue;
      const explicit=el.matches(popup+extra);
      const named=/(?:cookie[-_ ]?(?:notice|consent|banner|bar)|consent[-_ ]?(?:notice|banner|modal)|interstitial|popup|pop-up|toast|modal|backdrop|scrim)/i.test(label(el));
      if(!explicit&&!(named&&/^(fixed|absolute)$/.test(styles(el).position)))continue;
      // Avoid treating an entire application root as a popup.
      if(el.querySelector('main,[role=main]')&&!el.matches('dialog,[aria-modal=true]'))continue;
      removed.push(label(el));
      el.style.setProperty('display','none','important');
    }
  }
  const fingerprint = s => {let h=2166136261; for(let i=0;i<s.length;i++)h=Math.imul(h^s.charCodeAt(i),16777619);return (h>>>0).toString(16)};
  const boxes='display position flexDirection flexWrap justifyContent alignItems rowGap columnGap gridTemplateColumns gridTemplateRows paddingTop paddingRight paddingBottom paddingLeft marginTop marginRight marginBottom marginLeft overflowX overflowY boxSizing zIndex';
  const paint='backgroundColor backgroundImage backgroundSize backgroundPosition backgroundRepeat backgroundClip opacity boxShadow transform transformOrigin filter backdropFilter clipPath maskImage mixBlendMode outlineStyle outlineWidth outlineColor objectFit objectPosition';
  const borders='borderTopLeftRadius borderTopRightRadius borderBottomLeftRadius borderBottomRightRadius '+['Top','Right','Bottom','Left'].flatMap(side=>['Style','Color','Width'].map(prop=>'border'+side+prop)).join(' ');
  const type='fontFamily fontWeight fontSize fontStyle fontStretch fontVariationSettings fontFeatureSettings lineHeight letterSpacing textTransform textDecorationLine textAlign textShadow color whiteSpace wordSpacing webkitTextFillColor';
  const vector='fill stroke strokeWidth fillOpacity strokeOpacity';
  const pick=(s,props)=>Object.fromEntries(props.split(' ').map(k=>[k,s[k]]));
  const direct=e=>[...e.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join('').replace(/\s+/g,' ').trim();
  const colors=window.__canvasColors||new WeakMap();
  function canvas(e){
    try{
      const c=document.createElement('canvas'); c.width=64;c.height=64;
      const ctx=c.getContext('2d'); ctx.drawImage(e,0,0,64,64);
      const p=ctx.getImageData(0,0,64,64).data;
      if(extra){
        const sum=colors.get(e)||[0,0,0,0,0];
        for(let i=0;i<p.length;i+=4){
          for(let j=0;j<3;j++)sum[j]+=p[i+j]*p[i+3]/255;
          sum[3]+=p[i+3]; sum[4]++;
        }
        colors.set(e,sum);
      }
      return p.some(x=>x!==0)?fingerprint(String.fromCharCode(...p)):'blank';
    }catch{return 'unreadable'}
  }
  if(scrollOnly){
    // Sample at a fixed scroll position before offscreen JS animations pause.
    const tracks=window.__motionTracks=new WeakMap();
    // Inline opacity variables can change between scroll samples, then pause
    // offscreen. Observe distinct intermediate values, never just a style write.
    const fades=new WeakMap();
    window.__fadeObserver=new MutationObserver(records=>{
      for(const {target:e} of records){
        const raw=e.style?.getPropertyValue('--opacity')||e.style?.opacity;
        if(!raw)continue;
        const value=Number(raw);
        if(!(value>0 && value<1) || Math.abs(Number(styles(e).opacity)-value)>0.001)continue;
        if(fades.has(e) && fades.get(e)!==value){
          const t=tracks.get(e)||{};
          t.faded=true;
          tracks.set(e,t);
        }
        fades.set(e,value);
      }
    });
    window.__fadeObserver.observe(document.body,{attributes:true,subtree:true,attributeFilter:['style']});
    window.__sampleMotion=()=>{
      for(const e of document.body.querySelectorAll('*')){
        const r=e.getBoundingClientRect();
        if(!r.width||!r.height||r.bottom<0||r.top>innerHeight)continue;
        const t=tracks.get(e)||{};
        const s=styles(e);
        if(t.y===scrollY){
          if(t.transform!==s.transform)t.moved=true;
          if(t.opacity!==s.opacity)t.faded=true;
        }
        t.y=scrollY;t.transform=s.transform;t.opacity=s.opacity;
        tracks.set(e,t);
      }
    };
    window.__sampleMotion();
    const history=new WeakMap();
    window.__canvasHistory=history; window.__canvasColors=colors;
    window.__sampleCanvas=()=>{
      for (const e of document.querySelectorAll('canvas')){
        const r=e.getBoundingClientRect();
        if(!r.width||!r.height||r.bottom<0||r.top>innerHeight)continue;
        if(!history.has(e))history.set(e,new Set());
        history.get(e).add(canvas(e));
      }
    };
    window.__sampleCanvas();
    return;
  }
  function sample(){
    hide();
    for (const e of document.body.querySelectorAll('*')){
      if(!e.getClientRects().length)continue;
      const s=styles(e);
      if(s.visibility!=='visible') continue;
      const samples=observed.get(e)||[];
      samples.push([s.transform,e.localName==='canvas'?canvas(e):'',direct(e)]);
      observed.set(e,samples);
    }
  }
  const rates=new WeakMap(), rawBoxes=new WeakMap();
  function freeze(){
    window.__fadeObserver?.disconnect();
    hide();
    // Both sides sample the same phase. Keep keyframes and easing as evidence.
    for (const a of document.getAnimations()){
      const effect=a.effect, target=effect?.target;
      if(!target||!target.getClientRects().length)continue;
      try {
        const t=effect.getTiming();
        const meta={name:a.animationName||a.transitionProperty||'web',duration:t.duration,
          iterations:String(t.iterations),direction:t.direction,easing:t.easing,delay:t.delay,
          frames:fingerprint(JSON.stringify(effect.getKeyframes()))};
        if(!(a instanceof CSSTransition)){
          rates.set(target,[...(rates.get(target)||[]),a.playbackRate]);
          const list=animations.get(target)||[];list.push(meta);animations.set(target,list);
        }
        if(typeof a.currentTime==='number'){
          if(a instanceof CSSTransition)a.finish();
          else {a.pause();a.currentTime=t.delay+0.5*Number(t.duration||0)}
        }
      }catch{}
    }
    // Keep unmodified geometry for one-sided motion. Read all boxes before
    // changing any ancestor so descendants retain their actual position.
    const moving=[];
    for(const [e,samples] of observed){
      if(!e.isConnected||animations.has(e))continue;
      if(window.__motionTracks?.get(e)?.moved || new Set(samples.map(a=>a[0])).size>1){
        moving.push(e);
        for(const n of [e,...e.querySelectorAll('*')]){
          if(rawBoxes.has(n))continue;
          const r=n.getBoundingClientRect();
          rawBoxes.set(n,{rect:[r.x+scrollX,r.y+scrollY,r.width,r.height].map(v=>Math.round(v*100)/100),
            transform:styles(n).transform});
        }
      }
    }
    for(const e of moving){
      e.style.setProperty('transition-property','none','important');
      e.style.setProperty('transform','none','important');
    }
  }
  function snapshot(){
    const nodes={},fontNodes=[],warnings=[],motion=[];
    function walk(e,path){
      if(['style','script','link','template','noscript','meta','source','br','wbr'].includes(e.localName))return false;
      const s=styles(e);
      if(s.display==='none'||s.contentVisibility==='hidden'||(s.opacity==='0'&&!window.__motionTracks?.get(e)?.faded))return false;
      const rect=e.getBoundingClientRect();
      const tag=e.localName;
      const samples=observed.get(e)||[];
      const ownText=['video','audio','canvas','iframe'].includes(tag)?'':direct(e);
      const r=[rect.x+scrollX,rect.y+scrollY,rect.width,rect.height].map(x=>Math.round(x*100)/100);
      if(s.visibility==='visible'&&rect.width>0&&rect.height>0){
        const n=nodes[path]={tag,rect:r,layout:pick(s,boxes),paint:pick(s,paint),border:pick(s,borders)};
        if(rawBoxes.has(e))n.rawBox=rawBoxes.get(e);
        if(ownText||/^(input|textarea|select|button)$/.test(tag)){
          n.text=ownText||e.placeholder||'';
          if(ownText)fontNodes.push([path,e]);
          n.typography=pick(s,type);
        }
        if(e instanceof SVGElement){
          n.vector=pick(s,vector);
          if(tag==='svg'&&!animations.has(e)&&!e.querySelector('animate,animateTransform,animateMotion'))
            n.vector.paths=fingerprint([...e.querySelectorAll('path,use,polygon,polyline')].map(p=>p.getAttribute('d')||p.getAttribute('points')||p.getAttribute('href')).join('/'));
        }
        for(const pseudo of ['before','after']){
          const ps=getComputedStyle(e,'::'+pseudo);
          if(ps.display!=='none'&&!['none','normal'].includes(ps.content))
            n[pseudo]=pick(ps,'content width height '+paint+' '+type+' '+borders);
        }
        const flags=[];
        if(animations.has(e)){n.rates=rates.get(e);n.animations=animations.get(e);flags.push('keyframes')}
        else if(window.__motionTracks?.get(e)?.moved || new Set(samples.map(x=>x[0])).size>1){n.jsTransform=true;flags.push('transform')}
        if(window.__motionTracks?.get(e)?.faded){n.jsOpacity=true;flags.push('opacity')}
        if(tag==='canvas'){
          const frames=new Set([...(window.__canvasHistory?.get(e)||[]),...samples.map(x=>x[1])]);
          frames.delete('blank');frames.delete('unreadable');
          n.canvas={size:[e.width,e.height],signature:frames.size>1?'moving':([...frames][0]||samples.at(-1)?.[1])};
          if(frames.size>1){
            flags.push('canvas');
            const sum=colors.get(e);
            if(extra)n.canvases=sum?sum.slice(0,4).map(v=>Math.round(v/sum[4])):[];
          }
          if(!n.canvas.signature||['unreadable','blank'].includes(n.canvas.signature))warnings.push(path+' canvas not inspectable');
        }
        if(tag==='video'||tag==='img'||tag==='iframe'){
          n.media={src:e.currentSrc||e.src||'',alt:e.alt||''};
          if(tag==='video'){
            flags.push('video');
            n.media.loaded=e.readyState>=2&&e.videoWidth>0;
            n.media.size=[e.videoWidth,e.videoHeight];
            n.rates=[e.playbackRate];
            n.media.poster=e.poster;n.media.preload=e.preload;
            if(!n.media.src||n.media.src.startsWith('blob:'))warnings.push(path+' unknown video source');
          }else if(tag==='img'){
            n.media.loaded=e.complete&&e.naturalWidth>0;
            n.media.size=[e.naturalWidth,e.naturalHeight];
          }else if(rect.width>40&&rect.height>40)warnings.push(path+' embedded document');
          if(n.media.loaded===false&&rect.width>4&&rect.height>4)warnings.push(path+' media not loaded');
        }
        if(e.shadowRoot)warnings.push(path+' shadow tree');
        if(flags.length)motion.push({path,flags});
      }
      const count={};
      for(const child of e.children){
        if(tag==='details'&&!e.open&&child.localName!=='summary')continue;
        let k=child.localName;
        const i=(count[k]||0)+1;
        if(walk(child,path+'/'+k+'['+i+']'))count[k]=i;
      }
      return true;
    }
    walk(document.documentElement,'html');
    // Tag text nodes only after layout has been measured. CDP reports actual glyph fonts.
    fontNodes.forEach(([key,e],i)=>e.setAttribute('data-replay-font-probe',String(i)));
    return {url:location.href,title:document.title,viewport:[innerWidth,innerHeight],fontPaths:fontNodes.map(([k])=>k),removed,warnings,motion,nodes};
  }
  window.__designProbe={sample,freeze,snapshot};
  sample();
}
