import { readingAnswer } from '../readingSamples.mjs'

export default async function citations(page,{output}) {
 const state=page.__frontendAcceptance, results=[]
 const settle=()=>page.evaluate(async()=>{await document.fonts.ready;await Promise.all(document.getAnimations().filter(a=>a.effect?.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{})))})
 const paragraph='离线长段落用于核对阅读位置。所有结论都需要对应证据，未执行实验不写成成功。'
 state.data.messages['fx-notebook'].items[1].content=`${paragraph.repeat(50)}\n\n${readingAnswer}`
 state.data.note.content=`${paragraph.repeat(50)}\n\n${readingAnswer}`
 const sources=Array.from({length:4},(_,i)=>({...state.data.source,id:`source-${i+1}`,ref:`S${i+1}`,ordinal:i+1,title:`离线来源 ${i+1}`}))
 const routePattern='**/api/notebooks/fx-notebook/sources**'
 await page.route(routePattern,async route=>{
  const path=new URL(route.request().url()).pathname
  if(path.endsWith('/sources')) return route.fulfill({contentType:'application/json',body:JSON.stringify(sources)})
  const source=sources.find(s=>path.endsWith(`/${s.id}`))
  if(!source) return route.fallback()
  return route.fulfill({contentType:'application/json',body:JSON.stringify({...source,summary:paragraph.repeat(18),chunks:[{id:`chunk-${source.id}`,ref:`${source.ref}.1`,chunk_index:0,text:paragraph.repeat(15),meta:{}}]})})
 })
 await page.setViewportSize({width:390,height:844})
 await page.goto(`${state.baseURL}/agent/fx-notebook`)
 await page.locator('#workspace-main a[href="#cite-src-S1.1"]').last().waitFor()
 const readScroll=selector=>page.locator(selector).evaluate(el=>({scroll:el.scrollTop,page:document.documentElement.scrollTop}))
 for(const origin of ['main','right']) {
  await page.setViewportSize({width:390,height:844})
  if(origin==='right') {
   await page.getByRole('group',{name:'工作区面板'}).getByRole('button',{name:'Studio',exact:true}).click()
   await page.getByRole('button',{name:state.data.note.title,exact:false}).first().click()
   await page.locator('.mo-nb-note-open').waitFor()
  }
  const scrollSelector=origin==='main'?'.mo-nb-chat-scroll':'.mo-nb-note-open .mo-nb-col-body'
  const link=page.locator(`#workspace-${origin} a[href="#cite-src-S1.1"]`).last()
  await settle()
  await link.scrollIntoViewIfNeeded();await link.focus()
  await link.evaluate(el=>{window.offlineCitationOrigin=el})
  const before=await readScroll(scrollSelector)
  const beforeAnchor=await link.evaluate(el=>{const scroll=el.closest('.mo-nb-chat-scroll,.mo-nb-col-body');return el.getBoundingClientRect().top-scroll.getBoundingClientRect().top})
  await link.click()
  await page.getByRole('region',{name:'来源阅读'}).waitFor()
  await page.locator('.mo-nb-reader [aria-current="true"]').waitFor()
  const during=await readScroll(scrollSelector)
  const sourceScroll=await page.locator('.mo-nb-reader .mo-nb-col-body').evaluate(el=>el.scrollTop)
  if(state.citationReturnWidth) { await page.setViewportSize({width:state.citationReturnWidth,height:844});await settle() }
  await page.getByRole('button',{name:origin==='main'?'返回对话':'返回Studio',exact:true}).click()
  await page.waitForFunction(panel=>!document.querySelector(`#workspace-${panel}`).hidden,origin)
  await settle()
  const after=await readScroll(scrollSelector)
  const focused=await link.evaluate(el=>el===document.activeElement)
  const afterAnchor=await link.evaluate(el=>{const scroll=el.closest('.mo-nb-chat-scroll,.mo-nb-col-body');return el.getBoundingClientRect().top-scroll.getBoundingClientRect().top})
  const focusDetail=await page.evaluate(()=>({originalConnected:window.offlineCitationOrigin?.isConnected,active:document.activeElement?.outerHTML.slice(0,300)}))
  const shifted=state.citationReturnWidth?Math.abs(beforeAnchor-afterAnchor)>2:Math.abs(before.scroll-after.scroll)>2
  if(shifted||before.page!==during.page||before.page!==after.page||!focused) throw Error(`Citation return ${JSON.stringify({origin,before,during,after,beforeAnchor,afterAnchor,focused,focusDetail,sourceScroll})}`)
  results.push({origin,before,during,after,beforeAnchor,afterAnchor,focused,sourceScroll})
 }
 await page.setViewportSize({width:1440,height:900});await settle()
 const mainLink=page.locator('#workspace-main a[href="#cite-src-S1.1"]').last()
 await mainLink.click()
 await page.getByRole('button',{name:'返回对话',exact:true}).waitFor()
 await page.getByRole('group',{name:'工作区面板'}).getByRole('button',{name:'来源',exact:true}).click()
 await page.getByRole('navigation',{name:'来源（已收起）',exact:true}).getByRole('button',{name:'离线来源 2（已勾选）',exact:true}).click()
 await page.getByRole('button',{name:'返回来源列表',exact:true}).waitFor()
 if(await page.getByRole('button',{name:/^返回(Studio|对话)$/}).count()) throw Error('Direct source inherited an unrelated citation origin')
 await page.screenshot({path:`${output}/citation-direct-source-1440.png`,scale:'css',animations:'disabled'})
 return {results,directSourceClearsOldOrigin:true,noWrites:state.writes.length===0}
}
