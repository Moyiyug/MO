import { readingAnswer, readingCode } from '../readingSamples.mjs'

export default async function readingGallery(page,{output}) {
 const results=[], state=page.__frontendAcceptance
 await page.setViewportSize({width:1024,height:900})
 await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async text=>{window.offlineCopiedText=text}}}))
 for(const width of [280,400,720]) {
  await page.evaluate(async args=>{const {showReadingGallery}=await import('/tests/fixtures/frontend-redesign/readingGallery.tsx');window.removeReadingGallery=showReadingGallery(args)},{answer:readingAnswer+'\n\n已删除来源[S5.1]。不可用来源[S6.1]。',code:readingCode,width})
  await page.locator('[data-gallery-frame="final"] .m3-reading').waitFor()
  await page.evaluate(async()=>{await document.fonts.ready;await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))})
  const frames=await page.locator('[data-gallery-frame]').evaluateAll(elements=>elements.map(frame=>{
   const root=frame.querySelector('.m3-reading'),rect=root.getBoundingClientRect()
   return {frame:frame.dataset.galleryFrame,width:rect.width,liveBody:!!root.closest('[role="status"],[aria-live="polite"],[aria-live="assertive"]'),blocks:[...root.querySelectorAll('p,li,h1,h2,h3,pre')].filter(e=>!e.querySelector('.mo-cite,a[href^="#cite-"]')).map(e=>{const s=getComputedStyle(e),r=e.getBoundingClientRect();return{text:e.textContent,font:s.fontSize,line:s.lineHeight,width:r.width,height:r.height}})}
  }))
  if(frames[0].liveBody) throw Error('Streaming body must not announce every token')
  if(frames[0].blocks.length!==frames[1].blocks.length) throw Error(`Frame block count ${width}`)
  const different=frames[0].blocks.filter((a,i)=>{const b=frames[1].blocks[i];return a.font!==b.font||a.line!==b.line||Math.abs(a.width-b.width)>2||Math.abs(a.height-b.height)>2})
  if(different.length) throw Error(`Stream/final layout ${width}: ${JSON.stringify(different)}`)
  const final=page.locator('[data-gallery-frame="final"]')
  const paragraph=final.locator('p').filter({hasText:'第一句说明如何挑选入口'})
  const ownership=await paragraph.evaluate(el=>({text:el.textContent,groups:[...el.querySelectorAll('.mo-cite-group')].map(g=>g.textContent)}))
  if(ownership.text.indexOf('S1.1')>ownership.text.indexOf('第二句')||ownership.text.indexOf('S3.1')>ownership.text.indexOf('第三句')||ownership.groups.length!==3) throw Error(`Citation ownership ${JSON.stringify(ownership)}`)
  const more=final.getByRole('button',{name:'另 2 处',exact:true})
  await more.focus();await page.keyboard.press('Enter');await page.keyboard.press('Tab')
  const extra=await page.evaluate(()=>document.activeElement?.getAttribute('href'))
  if(extra!=='#cite-src-S3.1') throw Error(`Extra citation focus ${extra}`)
  await page.keyboard.press('Enter')
  if(await page.locator('#offline-reading-gallery').getAttribute('data-last-source')!=='S3.1') throw Error('Extra citation action')
  await page.keyboard.press('Escape')
  if(await more.getAttribute('aria-expanded')!=='false'||!await more.evaluate(el=>el===document.activeElement)) throw Error('Extra citation Escape return')
  if(await final.locator('a[href="#cite-src-S5.1"],a[href="#cite-src-S6.1"]').count()) throw Error('Unavailable citation falsely linked')
  if(!(await final.innerText()).includes('来源已删除')) throw Error('Deleted citation state missing')
  const codes=[]
  for(const line of readingCode) {
   const card=page.locator(`[data-code-length="${line.length}"]`)
   const pre=card.locator('pre')
   const before=await pre.evaluate(e=>({scroll:e.scrollWidth,client:e.clientWidth,whiteSpace:getComputedStyle(e).whiteSpace,text:e.textContent}))
   const toggle=card.getByRole('button',{name:'自动换行',exact:true})
   if(before.scroll>before.client+1) {
    await toggle.click()
    const after=await pre.evaluate(e=>({scroll:e.scrollWidth,client:e.clientWidth,whiteSpace:getComputedStyle(e).whiteSpace}))
    if(after.scroll>after.client+1) throw Error(`Wrap failed ${width}/${line.length}`)
   }
   await card.getByRole('button',{name:'复制代码',exact:true}).click()
   const copied=await page.evaluate(()=>window.offlineCopiedText)
   if(copied!==line) throw Error(`Copy altered source text ${width}/${line.length}: ${JSON.stringify(copied)}`)
   codes.push({length:line.length,...before,copiedExact:true})
  }
  const table=await page.locator('[data-gallery-table] .mo-md-table-wrap').evaluate(e=>{e.scrollLeft=e.scrollWidth;return{scroll:e.scrollWidth,client:e.clientWidth,left:e.scrollLeft,pageScroll:window.scrollX,overflow:document.documentElement.scrollWidth-innerWidth}})
  await page.locator('[data-gallery-literal]').getByRole('button',{name:'复制代码',exact:true}).click()
  const literalCopied=await page.evaluate(()=>window.offlineCopiedText)
  if(literalCopied!=='print("[S1.1] [E01] （待核实） 「推断」")\n  keep_spaces  ') throw Error(`Citation-like code text modified ${JSON.stringify(literalCopied)}`)
  if(table.scroll>table.client+1&&table.left===0||table.pageScroll||table.overflow>1) throw Error(`Table isolation ${width}`)
  await page.locator('#offline-reading-gallery').evaluate(e=>{e.scrollTop=0})
  await page.screenshot({path:`${output}/reading-gallery-${width}.png`,scale:'css',animations:'disabled'})
  results.push({width,frames,codes,table,ownership,literalCodeCopiedExactly:true,keyboardExtraSource:true,deletedAndUnavailableInactive:true})
  await page.evaluate(()=>window.removeReadingGallery())
 }
 return {results,clipboard:'intercepted writeText parameter; no host clipboard read',noWrites:state.writes.length===0}
}
