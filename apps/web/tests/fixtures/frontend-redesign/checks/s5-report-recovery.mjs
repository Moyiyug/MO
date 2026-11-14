import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function reportRecovery(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installTaskFlows(page)
  fixture.tasks['s5-workflow'].blocking = { kind: 'report_recovery', node: 'report_writer', reason: '需要决定如何继续报告', required_action: 'report_recovery' }
  fixture.events.splice(0, fixture.events.length, { task_id: 's5-workflow', seq: 1, node: 'report_writer', status: 'waiting_user', evidence_ids: [], logs: ['离线恢复审批样本'], created_at: '2026-11-13T00:00:00Z' })
  Object.assign(fixture.progress, { status: 'needs_review', phase: 'section_writing', phase_label: '撰写研究章节', message: '上次结果未能确认，需要决定如何继续。', wait_state: 'needs_review', can_leave_page: false, progress_percent: 62, recovery: { interrupt_id: 's5-report-interrupt', expected_plan_version: 1, expected_manifest_fingerprint: 'fixture-fingerprint', failure_code: 'MODEL_OUTCOME_UNKNOWN', allowed_actions: ['choose_bounded_report', 'reject'], requires_unknown_charge_ack: true, available_actions: [{ action: 'choose_bounded_report', decision_token: 'fixture-bounded-token', requires: ['budget', 'charge_ack'], suggested_budget: { max_logical_calls: 2, max_transport_attempts: 2, max_wall_seconds: 240 }, charge_ack_message: '上次调用的费用无法确认，再次请求可能产生重复费用。' }, { action: 'reject', decision_token: 'fixture-reject-token', requires: [] }] } })
  await page.goto(`${state.baseURL}/tasks/s5-workflow/workflow`)
  const recovery = page.getByRole('region', { name: '报告恢复', exact: true })
  await recovery.waitFor()
  assert.equal(await recovery.getByRole('button', { name: /批准.*重试|批准并开始/ }).count(), 0, 'Only server-allowed actions are shown')
  const bounded = recovery.getByRole('button', { name: '改为有限报告', exact: true })
  assert.equal(await bounded.isDisabled(), true)
  assert.equal(state.writes.length, 0)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-report-recovery-390.png`, scale: 'css', animations: 'disabled' })
  await recovery.getByRole('checkbox', { name: '我已知晓可能产生重复费用', exact: true }).check()
  const submitted = page.waitForResponse(response => response.url().endsWith('/api/tasks/s5-workflow/decisions') && response.request().method() === 'POST')
  await bounded.click()
  await submitted
  assert.equal(state.writes.length, 1)
  assert.deepEqual(state.writes[0].body, { decision_token: 'fixture-bounded-token', action: 'choose_bounded_report', charge_ack: true, start_execution: false, budget: { max_logical_calls: 2, max_transport_attempts: 2, max_wall_seconds: 240 } })
  assert.ok(state.writes.every(write => !write.path.endsWith('/execute')))
  assert.equal(await page.locator('#timeline-report_writer').getAttribute('data-status'), 'waiting_user')
  const start = page.getByRole('button', { name: '开始执行', exact: true })
  await start.waitFor()
  assert.equal(state.writes.length, 1, 'Approved recovery remains separate from execution')
  const expectedContext = structuredClone(fixture.tasks['s5-workflow'].execution_context)
  const started = page.waitForResponse(response => response.url().endsWith('/api/tasks/s5-workflow/execute') && response.request().method() === 'POST')
  await start.click()
  await started
  assert.equal(state.writes.length, 2)
  const startBody = state.writes[1].body
  for (const [key, value] of Object.entries(expectedContext)) assert.equal(startBody[key], value)
  assert.equal(typeof startBody.idempotency_key, 'string')
  assert.ok(startBody.idempotency_key.length > 8)
  return { allowedActionsRespected: true, chargeAcknowledgmentRequired: true, decisionNotExecution: true, noOptimisticNodeCompletion: true, explicitStartBoundToContext: true, writes: 2 }
}
