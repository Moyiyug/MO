export default async function foundation(page, { output }) {
  const state = page.__frontendAcceptance
  const paragraph = '阅读排版验收：先明确问题，再核对来源和证据。尚未运行的实验保持建议状态，不把推断改写为事实。'
  state.data.messages['fx-notebook'].items[1].content = `# 一级标题\n\n## 二级标题\n\n${paragraph.repeat(4)}\n\n### 三级标题\n\n- 紧列表第一项：${paragraph}\n- 紧列表第二项：${paragraph}\n\n1. 松列表第一项：${paragraph}\n\n2. 松列表第二项：${paragraph}\n\n\`\`\`text\n${'a'.repeat(50)}\n${'b'.repeat(75)}\n${'c'.repeat(100)}\n\`\`\`\n\n| 第一列 | 第二列 | 第三列 | 第四列 | 第五列 |\n| --- | --- | --- | --- | --- |\n| ${'标识'.repeat(40)} | 观察 | 依据 | 未执行 | 不作成功结论 |`
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  await page.locator('.mo-msg-prose').last().waitFor()
  const results = []
  for (const [width, height] of [[390, 844], [1024, 768], [1440, 900], [1920, 1080]]) {
    await page.setViewportSize({ width, height })
    await page.evaluate(() => document.fonts.ready)
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    results.push(await page.locator('.mo-msg-prose').last().evaluate(root => {
      const box = root.getBoundingClientRect()
      const compose = document.querySelector('.mo-nb-compose').getBoundingClientRect()
      return { viewport: innerWidth, width: box.width, center: box.x + box.width / 2, composerCenter: compose.x + compose.width / 2, overflow: document.documentElement.scrollWidth - innerWidth,
        text: [...root.querySelectorAll('p,li,h1,h2,h3,pre code')].map(e => { const s = getComputedStyle(e); return { tag:e.tagName, font:s.fontSize, line:s.lineHeight, marginTop:s.marginTop, marginBottom:s.marginBottom, width:e.getBoundingClientRect().width } }) }
    }))
    await page.locator('.mo-nb-chat-scroll').evaluate(node => { node.scrollTop = 0 })
    await page.screenshot({ path: `${output}/foundation-${width}.png`, scale: 'css', animations: 'disabled' })
  }
  const colors = await page.evaluate(() => {
    const pairs = [['--m3-on-surface','--m3-surface'],['--m3-on-surface-variant','--m3-surface-container'],['--m3-on-primary','--m3-primary'],['--m3-on-error-container','--m3-error-surface'],['--m3-on-warn','--m3-warn-surface'],['--m3-on-ok','--m3-ok-surface'],['--m3-on-primary-container','--m3-primary-selected']]
    const node = document.createElement('span');document.body.append(node)
    const read = name => { node.style.color = `var(${name})`; return getComputedStyle(node).color }
    const luminance = color => { const rgb = color.match(/[\d.]+/g).slice(0,3).map(Number).map(v => { v /= 255;return v <= .04045 ? v / 12.92 : ((v+.055)/1.055)**2.4 });return .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2] }
    const output = pairs.map(([fg,bg])=>{const f=read(fg),b=read(bg),l1=luminance(f),l2=luminance(b);return{fg,bg,foreground:f,background:b,ratio:(Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05)}})
    node.remove();return output
  })
  await page.emulateMedia({ reducedMotion: 'reduce' })
  const reducedMotion = await page.evaluate(() => ({ matches:matchMedia('(prefers-reduced-motion: reduce)').matches, longAnimations:document.getAnimations().filter(a => { const t=a.effect?.getTiming(); return t && Number(t.duration)>10 }).length }))
  for (const result of results) {
    if (result.overflow>1 || result.width>761) throw Error(`Reading overflow ${JSON.stringify(result)}`)
    const bad = result.text.filter(t => ['P','LI'].includes(t.tag) && (t.font!=='16px'||t.line!=='28px'))
    if(bad.length) throw Error(`Reading typography ${JSON.stringify({viewport:result.viewport,bad})}`)
    if(Math.abs(result.center-result.composerCenter)>2) throw Error(`Composer alignment ${result.viewport}`)
    if(result.text.some(t=>t.tag==='H2'&&(t.font!=='22px'||t.line!=='30px')||t.tag==='H3'&&(t.font!=='18px'||t.line!=='28px')||t.tag==='CODE'&&(t.font!=='13px'||t.line!=='21px'))) throw Error(`Heading/code typography ${result.viewport}`)
  }
  if(colors.some(c=>c.ratio<4.5)) throw Error(`Contrast ${JSON.stringify(colors)}`)
  if(!reducedMotion.matches||reducedMotion.longAnimations) throw Error('Reduced motion')
  return {results, colors, reducedMotion, noWrites:state.writes.length===0}
}
