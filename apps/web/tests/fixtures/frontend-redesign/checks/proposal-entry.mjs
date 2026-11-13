import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function proposalEntry(page, { output }) {
  const state = page.__frontendAcceptance
  state.diagnostics = { navigations: [], vite: [] }
  page.on('framenavigated', frame => { if (frame === page.mainFrame()) state.diagnostics.navigations.push(frame.url()) })
  page.on('console', message => { if (message.text().includes('[vite]')) state.diagnostics.vite.push(message.text()) })
  state.data.proposals = Array.from({ length: 18 }, (_, index) => ({ ...state.data.proposals[0], id: `proposal-list-${index}`, conversation_id: `proposal-list-${index}`, title: `第${index + 1}个研究方向：${'核对输入范围和研究证据，明确下一步要做什么。'.repeat(4)}` }))
  await page.route('**/api/proposals', route => {
    if (route.request().method() === 'GET') return route.fulfill({ contentType: 'application/json', body: JSON.stringify(state.data.proposals) })
    state.writes.push({ path: '/api/proposals', method: route.request().method(), body: route.request().postDataJSON() })
    return route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'synthetic-private-marker C:\\test-fixture\\upstream.log provider_key=not-a-real-key' }) })
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/proposals`)
  const idea = page.getByRole('textbox', { name: '研究想法', exact: true })
  const examples = page.getByRole('group', { name: '研究想法示例', exact: true })
  await examples.getByRole('button').first().click()
  if (!(await idea.inputValue()).trim() || state.writes.length) throw Error('Idea example failed to fill or automatically submitted')
  const fast = page.getByRole('radio', { name: /快速/ })
  const deep = page.getByRole('radio', { name: /深入/ })
  await fast.focus()
  await page.keyboard.press('ArrowRight')
  if (!await deep.isChecked()) throw Error('Depth choice is not keyboard accessible')
  const draft = '中文选字和创建失败后仍要保留的研究想法'
  await idea.fill(draft)
  await idea.dispatchEvent('compositionstart')
  await idea.dispatchEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 229, isComposing: true, bubbles: true })
  await idea.dispatchEvent('compositionend')
  if (state.writes.length) throw Error('Composition committed a proposal')
  await page.getByRole('button', { name: '开始开题', exact: true }).evaluate(button => { button.click(); button.click() })
  await page.getByRole('alert').first().waitFor()
  if (await idea.inputValue() !== draft || state.writes.length !== 1 || state.writes[0].body.depth !== 'deep') throw Error('Failed creation lost input, depth, or duplicate guard')
  if ((await page.locator('body').innerText()).includes('synthetic-private-marker')) throw Error('Proposal create exposed raw error detail')
  const results = []
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    const scope = page.locator('.mo-pr-gemini')
    const geometry = await scope.evaluate(el => ({ width: el.clientWidth, scroll: el.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
    if (geometry.scroll > geometry.width + 1 || geometry.page > geometry.viewport + 1) throw Error(`Proposal entry overflow ${JSON.stringify(geometry)}`)
    if (await page.evaluate(() => matchMedia('(pointer: coarse)').matches)) {
      const { failures } = await inspectTouchTargets(page, scope)
      if (failures.length) throw Error(`Proposal entry touch targets ${JSON.stringify(failures)}`)
    }
    results.push({ width, geometry })
    await page.screenshot({ path: `${output}/proposal-entry-${width}.png`, animations: 'disabled', scale: 'css' })
  }
  await page.getByRole('button', { name: /展开全部|全部历史/ }).click()
  await page.getByRole('heading', { name: '全部开题', exact: true }).waitFor()
  await page.getByRole('textbox', { name: '搜索开题', exact: true }).fill('不存在的样本')
  await page.getByText('没有匹配的开题。', { exact: true }).waitFor()
  await page.getByRole('button', { name: '清除搜索', exact: true }).click()
  if (await page.getByRole('region', { name: '开题列表', exact: true }).getByRole('button').count() !== 18) throw Error('Clearing history search failed to restore cards')
  await page.setViewportSize({ width: 390, height: 844 })
  if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth + 1)) throw Error('Long proposal history overflow')
  await page.screenshot({ path: `${output}/proposal-history-390.png`, animations: 'disabled', scale: 'css' })
  return { results, suggestionOnlyFills: true, nativeDepthKeyboard: true, syntheticCompositionProtected: true, failureDraftPreserved: true, publicErrorSafe: true, noDuplicateCreate: true, historySearchRestored: true }
}
