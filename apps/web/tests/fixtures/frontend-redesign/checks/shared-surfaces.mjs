export default async function surfaces(page,{output}) {
 const state=page.__frontendAcceptance, results=[]
 for(const path of ['/repro/fx-run','/settings/network']) {
  await page.goto(`${state.baseURL}${path}`)
  await page.locator('.m3-workspace-header').waitFor()
  for(const width of [390,1440]) {
   await page.setViewportSize({width,height:900})
   await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))))
   const geometry=await page.locator('.m3-workspace-header').evaluate(el=>{const h=el.querySelector('h1'),s=getComputedStyle(h),b=el.getBoundingClientRect();return {width:innerWidth,overflow:document.documentElement.scrollWidth-innerWidth,headerOverflow:el.scrollWidth-el.clientWidth,title:h.innerText,font:s.fontSize,line:s.lineHeight,bounds:{x:b.x,width:b.width}}})
   if(geometry.overflow>1||geometry.headerOverflow>1) throw Error(JSON.stringify(geometry))
   results.push({path,...geometry})
   await page.screenshot({path:`${output}/shared-${path.split('/')[1]}-${width}.png`,animations:'disabled',scale:'css'})
  }
 }
 return {results,noWrites:state.writes.length===0}
}
