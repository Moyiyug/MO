export default async function targets(page,{output}) {
 const state=page.__frontendAcceptance, results=[]
 const measure=async(label,selector)=>{
  await page.evaluate(async()=>{await document.fonts.ready;await Promise.all(document.getAnimations().filter(a=>a.effect?.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{})))})
  const sizes=await page.locator(selector).evaluateAll(elements=>elements.filter(e=>e.getBoundingClientRect().width>0).map(e=>{const r=e.getBoundingClientRect();return{text:e.getAttribute('aria-label')||e.innerText,width:r.width,height:r.height,left:r.left,right:r.right,top:r.top,bottom:r.bottom}}))
  if(!sizes.length) throw Error(`No targets ${selector}`)
  results.push({viewport:page.viewportSize().width,label,sizes})
 }
 for(const width of [320,390]) {
  await page.setViewportSize({width,height:844})
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  await page.getByRole('button',{name:'对话设置',exact:true}).waitFor()
  await measure('panel switch','.mo-nb-panel-switch button')
  await measure('chat mode','.mo-nb-chat-head .ui-seg button')
  await page.getByRole('button',{name:'对话设置',exact:true}).click()
  await measure('menu','[role="menuitem"]')
  await page.getByRole('menuitem',{name:'学习目标与对话设置'}).click()
  await page.getByRole('dialog').waitFor()
  await measure('dialog buttons','[role="dialog"] button.ui-btn')
  await page.screenshot({path:`${output}/shared-targets-${width}.png`,scale:'css',animations:'disabled'})
  await page.keyboard.press('Escape')
  await page.evaluate(async()=>{const {showFeedbackGallery}=await import('/tests/fixtures/frontend-redesign/stateGallery.tsx');window.removeStateGallery=showFeedbackGallery()})
  await page.locator('#offline-state-gallery [data-feedback]').last().waitFor()
  await measure('feedback actions','#offline-state-gallery button')
  const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth)
  if(overflow>1) throw Error(`Overflow ${width}: ${overflow}`)
  await page.evaluate(()=>window.removeStateGallery())
 }
 const short=results.flatMap(group=>group.sizes.filter(x=>x.width<47.9||x.height<47.9).map(x=>({viewport:group.viewport,label:group.label,...x})))
 if(short.length) throw Error(`Small touch targets ${JSON.stringify(short)}`)
 const overlaps=[]
 for(const group of results) for(let i=0;i<group.sizes.length;i++)for(let j=i+1;j<group.sizes.length;j++){const a=group.sizes[i],b=group.sizes[j];if(Math.min(a.right,b.right)-Math.max(a.left,b.left)>1&&Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>1) overlaps.push({group:group.label,a:a.text,b:b.text})}
 if(overlaps.length) throw Error(`Overlapping targets ${JSON.stringify(overlaps)}`)
 return {coarse:await page.evaluate(()=>matchMedia('(pointer:coarse)').matches),results,noWrites:state.writes.length===0}
}
