import {readingAnswer,readingCode} from '../readingSamples.mjs'
export default async function touch(page,{output}) {
 await page.setViewportSize({width:390,height:844})
 await page.evaluate(async args=>{const{showReadingGallery}=await import('/tests/fixtures/frontend-redesign/readingGallery.tsx');window.removeReadingGallery=showReadingGallery(args)},{answer:readingAnswer,code:readingCode,width:280})
 const frame=page.locator('[data-gallery-frame="final"]')
 const more=frame.getByRole('button',{name:'另 2 处',exact:true})
 await more.tap()
 await frame.locator('a[href="#cite-src-S4.1"]').first().tap()
 if(await page.locator('#offline-reading-gallery').getAttribute('data-last-source')!=='S4.1') throw Error('Touch additional source did not open')
 const sizes=await page.locator('[data-gallery-code] .m3-code-toolbar button').evaluateAll(elements=>elements.map(el=>{const r=el.getBoundingClientRect();return{text:el.innerText,width:r.width,height:r.height}}))
 if(sizes.some(r=>r.width<48||r.height<48)) throw Error(`Reading touch target ${JSON.stringify(sizes)}`)
 await more.tap()
 await page.screenshot({path:`${output}/reading-touch-390.png`,scale:'css',animations:'disabled'})
 return {coarse:await page.evaluate(()=>matchMedia('(pointer:coarse)').matches),additionalSourceTapped:true,sizes}
}
