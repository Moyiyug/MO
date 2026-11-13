import { installLearningFlows } from '../learningFlows.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function learningTouch(page, { output }) {
  const state = page.__frontendAcceptance
  const { notes } = await installLearningFlows(page)
  if (!await page.evaluate(() => matchMedia('(pointer: coarse)').matches)) throw Error('Run learning-touch with --touch')
  const results = [], issues = []
  async function inspect(name, scope) {
    const { targets, failures } = await inspectTouchTargets(page, scope)
    const geometry = await scope.evaluate(el => ({ width: el.clientWidth, scroll: el.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
    if (failures.length || geometry.scroll > geometry.width + 1 || geometry.page > geometry.viewport + 1) issues.push({ name, failures, geometry })
    results.push({ name, targets, geometry })
    await page.screenshot({ path: `${output}/learning-touch-${name}.png`, animations: 'disabled', scale: 'css' })
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const panels = page.getByRole('group', { name: '工作区面板' })
  await panels.getByRole('button', { name: 'Studio', exact: true }).click()
  for (const item of notes) {
    await page.getByRole('button', { name: item.title, exact: false }).first().click()
    const note = page.locator('.mo-nb-note-open:visible')
    await inspect(item.kind, note)
    if (item.kind === 'call_paths') {
      await note.getByRole('button', { name: '全屏查看流程图', exact: true }).click()
      await inspect('callpath-graph', page.getByRole('dialog'))
      await page.keyboard.press('Escape')
      await page.getByRole('dialog').waitFor({ state: 'hidden' })
    }
    await note.getByRole('button', { name: '返回 Studio', exact: true }).click()
  }
  await panels.getByRole('button', { name: '对话', exact: true }).click()
  await inspect('memory', page.getByRole('group', { name: '待确认的记忆', exact: true }))
  await page.getByRole('button', { name: '对话设置', exact: true }).click()
  await page.getByRole('menuitem', { name: '学习目标与对话设置', exact: true }).click()
  await inspect('settings', page.getByRole('dialog'))
  await page.getByRole('dialog').getByRole('button', { name: '取消', exact: true }).click()
  state.data.settings.guided = true
  await page.reload()
  const guided = page.getByRole('region', { name: '引导学习', exact: true })
  await guided.getByRole('textbox', { name: '你的回答', exact: true }).waitFor()
  await inspect('guided', guided)
  if (issues.length) throw Error(`Unreachable/small learning controls: ${JSON.stringify(issues)}`)
  if (state.writes.length) throw Error('Reading learning surfaces unexpectedly changed stored data')
  return { coarsePointerEmulation: true, results, noWrites: true }
}
