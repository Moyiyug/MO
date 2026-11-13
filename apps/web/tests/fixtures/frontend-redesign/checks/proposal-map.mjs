import { installProposalFlows } from '../proposalFlows.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function proposalMap(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, populated } = await installProposalFlows(page)
  controls.stage = 'landscape'
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/proposals/fx-proposal`)
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '进度', exact: true }).click()
  const open = page.getByRole('button', { name: /知识地图/ }).first()
  await open.click()
  const dialog = page.getByRole('dialog')
  await dialog.getByText('概念列表', { exact: true }).waitFor()
  if (await dialog.locator('.react-flow').isVisible().catch(() => false)) throw Error('Knowledge graph takes over the default reading surface')
  const second = dialog.getByRole('button').filter({ hasText: populated.knowledge_map.nodes[1].label }).first()
  await second.focus()
  await page.keyboard.press('Enter')
  await dialog.getByRole('heading', { name: populated.knowledge_map.nodes[1].label, exact: true }).waitFor()
  const choice = dialog.getByRole('radio', { name: /输入与评价方法/ })
  await choice.click()
  await dialog.getByRole('button', { name: '提交', exact: true }).click()
  await dialog.getByRole('alert').first().waitFor()
  if (!await choice.isChecked()) throw Error('Failed map answer lost its selection')
  controls.checkpoint = 'delayed'
  const pending = page.waitForRequest(request => request.url().endsWith('/checkpoint') && request.method() === 'POST')
  await dialog.getByRole('button', { name: '提交', exact: true }).click()
  await pending
  const third = dialog.getByRole('button').filter({ hasText: populated.knowledge_map.nodes[2].label }).first()
  if (!await third.isDisabled()) await third.click()
  const response = page.waitForResponse(result => result.url().endsWith('/checkpoint') && result.status() === 200)
  if (!controls.releaseCheckpoint) throw Error('Checkpoint delay not captured')
  controls.releaseCheckpoint()
  await response
  if (await dialog.getByRole('heading', { name: populated.knowledge_map.nodes[2].label, exact: true }).count()) {
    if (await dialog.getByText('答对了', { exact: true }).count()) throw Error('Late result for another concept shown on current concept')
    await second.click()
  }
  await dialog.getByText('答对了', { exact: true }).waitFor()
  const readingStyles = await dialog.locator('.mo-km-summary, .mo-km-stem, .mo-km-option span, .mo-km-result p').evaluateAll(elements => elements.map(element => {
    const style = getComputedStyle(element)
    return { text: element.textContent, size: style.fontSize, line: style.lineHeight }
  }))
  if (!readingStyles.length || readingStyles.some(style => style.size !== '16px' || style.line !== '28px')) throw Error(`Map prose too dense ${JSON.stringify(readingStyles)}`)
  if (state.writes.length !== 2 || state.writes.some(write => write.body.node_id !== 'map-two')) throw Error('Map selection wrote or answer target drifted')
  const results = []
  for (const mode of ['概念列表', '关系图']) {
    await dialog.getByText(mode, { exact: true }).click()
    if (mode === '关系图') await dialog.locator('.react-flow').waitFor()
    const geometry = await dialog.evaluate(el => ({ width: el.clientWidth, scroll: el.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
    if (geometry.scroll > geometry.width + 1 || geometry.page > geometry.viewport + 1) throw Error(`Map overflow ${JSON.stringify(geometry)}`)
    if (await page.evaluate(() => matchMedia('(pointer: coarse)').matches)) {
      const { failures } = await inspectTouchTargets(page, dialog)
      if (failures.length) throw Error(`Map targets ${JSON.stringify(failures)}`)
    }
    results.push({ mode, geometry })
    await page.screenshot({ path: `${output}/proposal-map-${mode}-390.png`, animations: 'disabled', scale: 'css' })
  }
  await page.keyboard.press('Escape')
  await dialog.waitFor({ state: 'hidden' })
  await page.waitForFunction(() => document.activeElement?.textContent?.includes('知识地图'))
  return { results, readingStyles, independentKeyboardList: true, failedChoiceRetained: true, lateResultBoundToNode: true, closeRestoresFocus: true, noReadOrSelectionWrites: true }
}
