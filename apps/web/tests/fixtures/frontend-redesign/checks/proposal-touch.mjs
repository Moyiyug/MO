import { installProposalFlows } from '../proposalFlows.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function proposalTouch(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, populated, stages } = await installProposalFlows(page)
  if (!await page.evaluate(() => matchMedia('(pointer: coarse)').matches)) throw Error('Run proposal-touch with --touch')
  await page.setViewportSize({ width: 390, height: 844 })
  const results = []
  for (const stage of stages) {
    controls.stage = stage
    populated.frontier = stage === 'intake' ? { stage, round: 1, open: true, questions: [{ id: 'frontier-long', kind: 'choice', question: '这次研究最希望解决什么问题？', options: ['理解方法边界并收集可核对的证据。'.repeat(4), '设计有明确输入条件和停止条件的对照实验。'.repeat(4)], recommended_answer: '先理解方法边界', why: '这会影响后续资料选择与验收方式。' }] } : null
    await page.goto(`${state.baseURL}/proposals/fx-proposal`)
    const panels = page.getByRole('group', { name: '工作区面板' })
    for (const name of ['进度', '契约']) {
      await panels.getByRole('button', { name, exact: true }).click()
      const scope = page.locator(name === '进度' ? '#workspace-left' : '#workspace-right')
      const { targets, failures } = await inspectTouchTargets(page, scope)
      const geometry = await scope.evaluate(el => ({ width: el.clientWidth, scroll: el.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
      if (failures.length || geometry.scroll > geometry.width + 1 || geometry.page > geometry.viewport + 1) throw Error(`Proposal touch failure ${JSON.stringify({ stage, name, failures, geometry })}`)
      results.push({ stage, panel: name, targets, geometry })
      await page.screenshot({ path: `${output}/proposal-touch-${stage}-${name}.png`, animations: 'disabled', scale: 'css' })
    }
    const summary = await inspectTouchTargets(page, page.getByRole('region', { name: '当前开题进度', exact: true }))
    if (summary.failures.length) throw Error(`Stage entry controls ${JSON.stringify(summary.failures)}`)
  }
  if (state.writes.length) throw Error('Reading proposal phases changed server state')
  return { stages: 5, panelSurfaces: results.length, coarsePointerEmulation: true, results, noWrites: true }
}
