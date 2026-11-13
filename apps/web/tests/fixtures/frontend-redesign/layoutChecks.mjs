// After installOffline: set page.__frontendAcceptance.layoutRange = [start, end].
// 32 states: open/closed sides × source reader × note × chat/guided; 3 viewports each.
export default async function layoutChecks(page) {
  const state = page.__frontendAcceptance
  const [start, end] = state.layoutRange ?? [0, 32]
  const results = []
  const writesBefore = state.writes.length
  const settle = () => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  for (let mask = start; mask < end; mask += 1) {
    const selected = { left: Boolean(mask & 1), right: Boolean(mask & 2), reader: Boolean(mask & 4), note: Boolean(mask & 8), guided: Boolean(mask & 16) }
    state.data.settings.guided = selected.guided
    await page.setViewportSize({ width: 1920, height: 1080 })
    await page.goto(`${state.baseURL ?? 'http://127.0.0.1:5174'}/agent/fx-notebook`)
    await page.locator('#workspace-main').waitFor()
    await page.evaluate(() => document.fonts.ready)
    if (selected.reader) {
      await page.getByRole('button', { name: /^离线来源：/ }).click()
      await page.locator('.mo-nb-reader').waitFor()
    }
    if (selected.note) {
      await page.getByRole('button', { name: /^离线长笔记与未保存编辑样本/ }).click()
      await page.locator('.mo-nb-note-open').waitFor()
    }
    if (!selected.guided) await page.locator('.mo-nb-compose textarea').fill(`面板组合 ${mask} 的草稿`)
    for (const side of ['left', 'right']) {
      if (!selected[side]) await page.locator(`.mo-nb-panel-switch [aria-controls="workspace-${side}"]`).click()
    }
    for (const [width, height] of [[390, 844], [1024, 768], [1440, 900]]) {
      await page.setViewportSize({ width, height })
      await settle()
      const geometry = await page.evaluate(() => ({
        width: innerWidth,
        overflow: document.documentElement.scrollWidth - innerWidth,
        panels: [...document.querySelectorAll('.mo-nb-panel')].map(node => ({ id: node.id, hidden: node.hidden, width: node.getBoundingClientRect().width, height: node.getBoundingClientRect().height })),
        reader: Boolean(document.querySelector('.mo-nb-reader')),
        note: Boolean(document.querySelector('.mo-nb-note-open')),
      }))
      const visible = geometry.panels.filter(panel => !panel.hidden)
      const main = geometry.panels.find(panel => panel.id === 'workspace-main')
      if (geometry.overflow > 1 || visible.some(panel => panel.width < 1 || panel.height < 200)) throw new Error(`Unusable panel: ${JSON.stringify({ mask, geometry })}`)
      if (width < 1024 && visible.length !== 1) throw new Error(`Compact panel count: ${mask}`)
      if (width >= 1024 && (main.hidden || main.width < (width >= 1440 ? 560 : 520) - 1)) throw new Error(`Main width: ${JSON.stringify({ mask, geometry })}`)
      if (width === 1024 && visible.length > 2) throw new Error(`Too many medium panels: ${mask}`)
      if (geometry.reader !== selected.reader || geometry.note !== selected.note) throw new Error(`Lost selected content: ${mask}`)
      if (!selected.guided && await page.locator('.mo-nb-compose textarea').inputValue() !== `面板组合 ${mask} 的草稿`) throw new Error(`Lost draft: ${mask}`)
      results.push({ mask, selected, ...geometry })
    }
    await page.setViewportSize({ width: 390, height: 844 })
    for (const panel of ['left', 'main', 'right']) {
      await page.locator(`.mo-nb-panel-switch [aria-controls="workspace-${panel}"]`).click()
      await page.locator(`#workspace-${panel}`).waitFor()
      if (await page.locator('.mo-nb-panel:not([hidden])').count() !== 1) throw new Error(`Tab switch: ${mask}/${panel}`)
    }
  }
  if (state.writes.length !== writesBefore) throw new Error('Layout interaction submitted a backend mutation')
  state.layoutResults = [...(state.layoutResults ?? []), ...results]
  state.data.settings.guided = false
  return { states: end - start, measurements: results.length, passed: true, results }
}
