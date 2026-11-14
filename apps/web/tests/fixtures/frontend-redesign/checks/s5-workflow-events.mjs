import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function workflowEvents(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installTaskFlows(page)
  await page.goto(`${state.baseURL}/tasks/s5-workflow/workflow`)
  const waiting = page.locator('#timeline-sandbox_runner')
  await page.waitForFunction(() => document.getElementById('timeline-sandbox_runner')?.dataset.status === 'waiting_user')
  assert.equal(await page.locator('#timeline-paper_research').getAttribute('data-status'), 'completed', 'Older event cannot regress a completed node')
  assert.equal(await page.locator('#timeline-code_understanding').getAttribute('data-status'), 'completed')
  assert.equal(await page.getByRole('list', { name: '执行步骤', exact: true }).locator(':scope > li').count(), 6)
  assert.equal(state.writes.length, 0)
  await page.getByRole('button', { name: '查看依赖关系', exact: true }).click()
  await page.getByRole('region', { name: '工作流节点图', exact: true }).waitFor()
  await page.screenshot({ path: `${output}/s5-workflow-graph-1440.png`, scale: 'css', animations: 'disabled' })
  await page.getByRole('button', { name: '收起依赖关系图', exact: true }).click()
  await page.getByRole('button', { name: '批准并继续', exact: true }).click()
  await page.getByText('审批已提交，等待工作流恢复', { exact: true }).waitFor()
  assert.equal(await waiting.getAttribute('data-status'), 'waiting_user', 'Accepted approval is not a completed node')
  assert.equal(state.writes.length, 1)
  assert.equal(state.writes[0].path, '/api/tasks/s5-workflow/steps/sandbox_runner/approve')
  assert.deepEqual(state.writes[0].body, { approved: true, interrupt_id: 's5-step-interrupt-1', approval_fingerprint: fixture.approvalScope.fingerprint })

  fixture.tasks['s5-workflow'].blocking = null
  fixture.controls.progressRead = 503
  const event = (seq, node, status) => ({ task_id: 's5-workflow', seq, node, status, evidence_ids: [], created_at: '2026-11-13T00:05:00Z', logs: ['离线状态对账样本'] })
  fixture.events.push(event(5, 'sandbox_runner', 'completed'), event(6, 'report_writer', 'running'))
  await page.waitForFunction(() => document.getElementById('timeline-report_writer')?.dataset.status === 'running', undefined, { timeout: 15000 })
  await page.getByText(/暂时无法读取.*报告进度|报告进度.*读取失败/).waitFor({ timeout: 20000 })
  assert.equal(await page.locator('#timeline-report_writer').getAttribute('data-status'), 'running', 'Progress read failure cannot fabricate execution failure')
  assert.ok(fixture.reads.some(path => path.includes('/events?since=4')), 'Reconnect resumes from the accepted sequence watermark')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-workflow-progress-stale-390.png`, scale: 'css', animations: 'disabled' })

  fixture.controls.progressRead = 200
  fixture.tasks['s5-workflow'].status = 'REPORT_DRAFT'
  fixture.events.push(event(7, 'comparison', 'completed'), event(8, 'critic_review', 'completed'), event(9, 'report_writer', 'completed'))
  await page.getByRole('link', { name: '查看报告', exact: true }).waitFor({ timeout: 15000 })
  assert.equal(await page.locator('#timeline-report_writer').getAttribute('data-status'), 'completed')
  const finalSteps = await page.getByRole('list', { name: '执行步骤', exact: true }).locator(':scope > li').evaluateAll(items => items.map(item => ({ id: item.id, status: item.dataset.status })))
  assert.equal(finalSteps.length, 6)
  assert.ok(finalSteps.every(step => step.status === 'completed'), `Observed terminal events must reconcile every node: ${JSON.stringify(finalSteps)}`)
  assert.equal(state.writes.length, 1, 'Reading, reconnecting and reconciliation cannot execute the task again')
  return { outOfOrderAndDuplicateIgnored: true, reconnectUsesWatermark: true, approvalNotOptimistic: true, progressFailureNotBusinessFailure: true, finalServerStateConfirmed: true, finalSteps, writes: 1 }
}
