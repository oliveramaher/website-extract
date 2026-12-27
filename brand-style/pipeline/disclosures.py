"""Offline behavior for unhydrated accordion widgets whose answer is already in the DOM."""

ACCORDION = r"""(()=>{
  document.addEventListener('click', event => {
    const trigger=event.target.closest?.('button[data-slot="accordion-trigger"][aria-expanded]')
    if(!trigger||trigger.disabled||trigger.getAttribute('aria-disabled')==='true')return
    const item=trigger.closest('[data-slot="accordion-item"]')
    const panel=item?.querySelector('[data-slot="accordion-content"]')
    if(!panel||!panel.textContent.trim())return
    const before=trigger.getAttribute('aria-expanded')
    const state=panel.dataset.state
    // Allow hydrated framework handlers and their first render to win.
    requestAnimationFrame(()=>requestAnimationFrame(()=>{
      if(event.defaultPrevented||!trigger.isConnected||trigger.getAttribute('aria-expanded')!==before||
         panel.dataset.state!==state)return
      const open=before!=='true'
      trigger.setAttribute('aria-expanded',String(open))
      for(const node of [item,trigger,panel])node.dataset.state=open?'open':'closed'
      if(panel.hidden)panel.hidden=false
    }))
  }, true)
})()"""


def offline_accordion(doc):
    if 'data-slot="accordion-trigger"' not in doc or 'data-extract-accordion' in doc:
        return doc
    before, end, after = doc.rpartition('</body>')
    script = '<script data-extract-accordion>' + ACCORDION + '</script>'
    return before + script + end + after if end else doc + script
