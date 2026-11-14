import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function workbenchPermission(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  const run = fixture.runs['s4-needs_user']
  Object.assign(run, { session_id: 'fx-session', pending_questions: [] })
  state.controls.approvalItems = [structuredClone(state.data.approval)]
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/repro/s4-needs_user`)
  const card = page.getByTestId('repro-approval')
  await card.waitFor()
  await page.getByRole('tabpanel', { name: '概览', exact: true }).evaluate(async element => {
    await element.ownerDocument.fonts.ready
    await Promise.all(element.getAnimations({ subtree: true }).filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => {})))
  })
  assert.ok(run.steps.length >= 20 && run.timeline.length >= 20)
  const bounds = await card.boundingBox()
  assert.ok(bounds && bounds.y >= 0 && bounds.y < 748, 'Current permission appears ahead of twenty historical outputs')
  for (const name of ['允许一次', '拒绝']) {
    const decision = await card.getByRole('button', { name, exact: true }).boundingBox()
    assert.ok(decision && decision.y >= 0 && decision.y + decision.height <= 748, `Short-command decision stays above bottom navigation: ${JSON.stringify(decision)}`)
  }
  assert.notEqual(await card.getByRole('button', { name: '允许一次', exact: true }).evaluate(element => element === document.activeElement), true)
  await page.screenshot({ path: `${output}/s4-workbench-permission-390.png`, scale: 'css', animations: 'disabled' })
  await card.getByRole('button', { name: '允许一次', exact: true }).click()
  await page.getByText('许可决定提交失败。', { exact: true }).waitFor()
  assert.equal(state.writes.length, 1)
  assert.ok(await card.getByRole('button', { name: '允许一次', exact: true }).isDisabled())
  const tabs = page.getByRole('tablist', { name: '复现工作台内容', exact: true })
  await tabs.getByRole('tab', { name: '运行记录', exact: true }).click()
  await tabs.getByRole('tab', { name: '概览', exact: true }).click()
  assert.ok(await card.getByRole('button', { name: '允许一次', exact: true }).isDisabled())
  state.controls.approvalRead = 503
  await page.getByRole('button', { name: '核对许可状态', exact: true }).click()
  await page.getByText('许可读取失败，状态暂未同步。', { exact: true }).waitFor()
  assert.equal(state.writes.length, 1)
  state.controls.approvalRead = 200
  await page.getByRole('button', { name: '核对许可状态', exact: true }).click()
  await page.getByText('服务仍在等待决定。可以重新选择。', { exact: true }).waitFor()
  assert.equal(state.writes.length, 1, 'Reconciliation only reads; it never repeats the permission decision')
  state.controls.approvalDecision = 200
  await card.getByRole('button', { name: '拒绝', exact: true }).click()
  await card.waitFor({ state: 'hidden' })
  assert.equal(state.writes.length, 2)
  assert.ok(state.writes.every(item => item.path.startsWith('/kernel/approvals/')))
  return { currentPermissionBeforeHistory: true, noAutofocusAllow: true, failedDecisionSurvivesTabs: true, failedReadCannotUnlock: true, explicitDecisionAfterRead: true, noExecutionRequest: true }
}
