export default async function staleRepro(page,{output}) {
 const state=page.__frontendAcceptance, results=[]
 for(const pending of [false,true]) {
  let reads=0
  const matcher='**/repro/runs/fx-run'
  await page.route(matcher, async route=>{
   if(route.request().method()!=='GET') throw Error('Unexpected mutation')
   reads++
   const run={...state.data.run,status:'running',stage_zh:'离线运行样本',pending_questions:pending?[{id:'q-offline',kind:'text',topic:'范围',question:'请补充样本范围',options:[],round:1,answer:null}]:[]}
   await route.fulfill({status:reads===1?200:503,contentType:'application/json',body:JSON.stringify(reads===1?run:{detail:'离线读取失败'})})
  })
  await page.setViewportSize({width:1440,height:900})
  await page.goto(`${state.baseURL}/repro/fx-run`)
  await page.locator('[data-feedback="stale"]').waitFor({timeout:15000})
  const geometry=await page.evaluate(()=>{
   const rect=s=>{const e=document.querySelector(s),r=e.getBoundingClientRect();return{top:r.top,bottom:r.bottom,height:r.height,scroll:e.scrollHeight,client:e.clientHeight}}
   return{workbench:rect('.repro-wb'),grid:rect('.repro-wb-grid'),center:rect('.repro-center'),log:rect('.repro-log'),feedback:rect('[data-feedback="stale"]'),overflow:document.documentElement.scrollWidth-innerWidth}
  })
  results.push({pending,reads,...geometry})
  await page.screenshot({path:`${output}/stale-repro-${pending?'pending':'plain'}.png`,animations:'disabled',scale:'css'})
  await page.unroute(matcher)
 }
 if(results.some(r=>r.grid.bottom>r.workbench.bottom+1||r.grid.height<150||r.center.bottom>r.grid.bottom+1||r.center.scroll<=r.center.client||r.grid.top<r.feedback.bottom||r.feedback.scroll>r.feedback.client+1||r.overflow>1)) throw Error(`Cached error layout ${JSON.stringify(results)}`)
 return {results,noWrites:state.writes.length===0}
}
