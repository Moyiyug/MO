import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function workflowAuthority(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installTaskFlows(page)
  const event = (seq, node, status) => ({ task_id: 's5-workflow', seq, node, status, evidence_ids: [], created_at: '2026-11-13T00:05:00Z', logs: ['离线状态核对样本'] })

  fixture.events.splice(0, fixture.events.length, event(1, 'sandbox_runner', 'running'))
  await page.goto(`${state.baseURL}/tasks/s5-workflow/workflow`)
  await page.getByRole('button', { name: '批准并继续', exact: true }).waitFor()
  assert.equal(await page.locator('#timeline-sandbox_runner').getAttribute('data-status'), 'waiting_user', 'Durable blocker must supersede stale running event')
  await page.screenshot({ path: `${output}/s5-workflow-authority-waiting-1440.png`, scale: 'css', animations: 'disabled' })

  // The stream accepts seq 3, then discards delayed seq 2. GET is authoritative:
  // a terminal task cannot keep the old waiting approval active. Unobserved
  // pending steps must not become successful merely because a report exists.
  fixture.tasks['s5-workflow'].status = 'REPORT_DRAFT'
  fixture.tasks['s5-workflow'].blocking = null
  fixture.events.splice(0, fixture.events.length,
    event(1, 'sandbox_runner', 'waiting_user'),
    event(3, 'report_writer', 'completed'),
    event(2, 'sandbox_runner', 'completed'))
  await page.reload()
  await page.getByRole('link', { name: '查看报告', exact: true }).waitFor()
  await page.waitForFunction(() => document.getElementById('timeline-report_writer')?.dataset.status === 'completed')
  const items = await page.getByRole('list', { name: '执行步骤', exact: true }).locator(':scope > li').evaluateAll(nodes => nodes.map(node => ({ id: node.id, status: node.dataset.status })))
  state.diagnostics = { items, taskStatus: fixture.tasks['s5-workflow'].status }
  assert.ok(items.every(item => !['waiting_user', 'running'].includes(item.status)), `Terminal task cannot retain an active step: ${JSON.stringify(items)}`)
  assert.equal(items.filter(item => item.status === 'completed').length, 1, 'Only the observed completed step can claim success')
  assert.equal(await page.getByRole('button', { name: '批准并继续', exact: true }).count(), 0)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-workflow-authority-terminal-390.png`, scale: 'css', animations: 'disabled' })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.getByRole('button', { name: '查看依赖关系', exact: true }).click()
  const graph = page.getByRole('region', { name: '工作流节点图', exact: true })
  await graph.waitFor()
  await graph.getByTestId('flow-node').filter({ hasText: '检查复现条件' }).getByText('状态未确认', { exact: true }).waitFor()
  assert.equal(state.writes.length, 0)
  return { durableBlockerSupersedesRunning: true, terminalRemovesStaleWaiting: true, unobservedStepsNotSuccessful: true, graphMatchesList: true, finalSteps: items, writes: 0 }
}
