import { installProposalFlows } from '../proposalFlows.mjs'

export default async function proposalAdvanceRecovery(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, stages, view } = await installProposalFlows(page)
  let advanceCalls = 0
  let force = false
  await page.route('**/api/proposals/fx-proposal', route => {
    if (controls.read !== 200) return route.fallback()
    const current = view()
    if (force) current.gate = { ok: false, reason: '离线软条件尚未满足，可以明确选择跳过' }
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify(current) })
  })
  await page.route('**/api/proposals/fx-proposal/advance', async route => {
    state.writes.push({ path: new URL(route.request().url()).pathname, method: route.request().method(), body: route.request().postDataJSON() })
    advanceCalls += 1
    controls.stage = stages[stages.indexOf(controls.stage) + 1]
    await route.abort('connectionreset')
  })
  await page.setViewportSize({ width: 390, height: 844 })
  const results = []
  for (force of [false, true]) {
    controls.stage = 'intake'
    controls.read = 200
    const before = advanceCalls
    await page.goto(`${state.baseURL}/proposals/fx-proposal`)
    await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '进度', exact: true }).click()
    const next = page.getByRole('button', { name: force ? '跳过，继续' : '下一阶段', exact: true })
    await next.click()
    const reconcile = page.getByRole('button', { name: '核对当前进度', exact: true })
    await reconcile.waitFor()
    if (!await next.isDisabled()) {
      const replay = page.waitForEvent('requestfailed', request => request.url().endsWith('/advance'))
      await next.click()
      await replay
      throw Error(`Unconfirmed advance permitted replay: ${advanceCalls - before} writes, force ${force}, server stage ${controls.stage}`)
    }
    controls.read = 503
    const failedRead = page.waitForResponse(response => response.url().endsWith('/api/proposals/fx-proposal') && response.status() === 503)
    await reconcile.click()
    await failedRead
    if (!await next.isDisabled() || advanceCalls !== before + 1) throw Error('Failed progress read released the unknown action')
    controls.read = 200
    await reconcile.click()
    await page.getByRole('region', { name: '当前开题进度' }).getByText('当前阶段 · 研究现状', { exact: true }).waitFor()
    if (advanceCalls !== before + 1 || controls.stage !== 'landscape') throw Error('Reconciliation advanced more than one stage')
    results.push({ force, calls: advanceCalls - before, confirmedStage: controls.stage })
    await page.screenshot({ path: `${output}/proposal-advance-recovery-${force}-390.png`, animations: 'disabled', scale: 'css' })
  }
  if (state.writes.length !== 2 || state.writes[0].body.force !== false || state.writes[1].body.force !== true) throw Error('Wrong advance operation or unexpected mutation')
  return { results, advanceCalls, blockedUntilRead: true, failedReadRetainsProtection: true, noAutomaticReplay: true }
}
