"""Recover finite CSS entrances whose original scroll controller did not run."""

ENTRANCES = r"""(()=>{
  const watch = new IntersectionObserver(entries=>{
    for(const entry of entries){
      if(!entry.isIntersecting)continue
      const node=entry.target
      watch.unobserve(node)
      if(node.closest('[hidden],[inert],[aria-hidden=true],dialog,details:not([open]),[role=menu],[role=tooltip]'))continue
      for(const animation of node.getAnimations()){
        if(!(animation instanceof CSSAnimation)||animation.playState!=='paused')continue
        const effect=animation.effect, timing=effect.getComputedTiming()
        if(effect.target!==node||timing.iterations!==1||timing.progress>0)continue
        const frames=effect.getKeyframes().filter(frame=>frame.opacity!==undefined)
        if(Number(frames[0]?.opacity)===0&&Number(frames.at(-1)?.opacity)===1)animation.play()
      }
    }
  })
  // Scope recovery to content groups with a hidden heading, never hover or carousel effects.
  for(const heading of document.querySelectorAll('h1,h2,h3')){
    if(!heading.offsetWidth||getComputedStyle(heading).opacity!=='0')continue
    if(!heading.getAnimations().some(a=>a.playState==='paused'))continue
    for(const node of heading.parentElement.children){
      if(getComputedStyle(node).opacity==='0')watch.observe(node)
    }
  }
})()"""


def offline_entrances(doc):
    return doc.replace('</body>', '<script>'+ENTRANCES+'</script></body>', 1)
