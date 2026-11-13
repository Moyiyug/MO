export default async function sharedStates(page, { output }) {
  const state = page.__frontendAcceptance
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  await page.getByRole('button', { name: '对话设置', exact: true }).waitFor()
  const trigger = page.getByRole('button', { name: '对话设置', exact: true })
  await trigger.focus(); await page.keyboard.press('Tab')
  await page.evaluate(() => { window.offlineExpectedNextFocus = document.activeElement })
  await trigger.focus(); await page.keyboard.press('ArrowDown')
  await page.getByRole('menuitem', { name: '学习目标与对话设置' }).waitFor()
  await page.keyboard.press('Tab')
  await page.waitForFunction(() => document.activeElement === window.offlineExpectedNextFocus).catch(async()=>{throw Error(`Menu Tab focus ${JSON.stringify(await page.evaluate(()=>({expected:window.offlineExpectedNextFocus?.outerHTML.slice(0,500),actual:document.activeElement?.outerHTML.slice(0,500),connected:window.offlineExpectedNextFocus?.isConnected,menu:!!document.querySelector('[role="menu"]')})))}`)})
  await trigger.focus(); await page.keyboard.press('ArrowDown')
  await page.getByRole('menuitem', { name: '学习目标与对话设置' }).waitFor()
  await page.keyboard.press('Enter')
  await page.getByRole('dialog', { name: '学习目标与对话设置' }).waitFor()
  const dialogOverflow = await page.getByRole('dialog').evaluate(el => ({ x:el.scrollWidth-el.clientWidth, height:el.getBoundingClientRect().height, viewport:innerHeight }))
  await page.keyboard.press('Escape')
  await page.waitForFunction(() => document.activeElement?.getAttribute('aria-label') === '对话设置')
  await page.evaluate(async () => { const {showFeedbackGallery} = await import('/tests/fixtures/frontend-redesign/stateGallery.tsx'); window.removeStateGallery = showFeedbackGallery() })
  await page.locator('#offline-state-gallery [data-feedback]').last().waitFor()
  const gallery = await page.locator('#offline-state-gallery').evaluate(root => {
    const luminance = color => {const rgb=color.match(/[\d.]+/g).slice(0,3).map(Number).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4});return .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2]}
    return [...root.querySelectorAll('[data-feedback]')].map(el=>{const s=getComputedStyle(el), f=luminance(s.color),b=luminance(s.backgroundColor),r=el.getBoundingClientRect();return {state:el.dataset.feedback,role:el.querySelector('[role]').getAttribute('role'),ratio:(Math.max(f,b)+.05)/(Math.min(f,b)+.05),overflow:el.scrollWidth-el.clientWidth,width:r.width}})
  })
  await page.screenshot({path:`${output}/shared-states-390.png`,scale:'css',animations:'disabled'})
  if (gallery.length!==12||gallery.some(x=>x.overflow>1||x.ratio<4.5)||dialogOverflow.x>1||dialogOverflow.height>dialogOverflow.viewport) throw Error(`Shared states ${JSON.stringify({gallery,dialogOverflow})}`)
  await page.evaluate(()=>window.removeStateGallery())
  return {gallery,dialogOverflow,regularMenuTabAdvances:true,keyboardMenuDialogReturn:true,writes:state.writes.length}
}
