import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function stepScope(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installTaskFlows(page)
  const task = fixture.tasks['s5-workflow']
  await page.goto(`${state.baseURL}/tasks/s5-workflow/workflow`)
  const objects = page.getByRole('list', { name: '此次授权的完整对象', exact: true })
  await objects.waitFor()
  assert.equal(await objects.locator(':scope > li').count(), 2)
  for (const target of fixture.approvalScope.targets) {
    assert.ok((await objects.innerText()).includes(target.repo_url))
    assert.equal(await objects.locator('code').filter({ hasText: target.command }).innerText(), target.command, 'Full command must be reviewable before approval')
  }
  const commandType = await objects.locator('pre').first().evaluate(element => ({ fontSize: getComputedStyle(element).fontSize, lineHeight: getComputedStyle(element).lineHeight }))
  assert.deepEqual(commandType, { fontSize: '13px', lineHeight: '21px' })
  await page.getByText(fixture.approvalScope.consequences, { exact: true }).waitFor()
  const internalActionEnumCount = await page.getByText('approve_step', { exact: true }).count()
  assert.equal(state.writes.length, 0)
  await page.reload()
  await objects.waitFor()
  assert.equal(await objects.locator('code').first().innerText(), fixture.approvalScope.targets[0].command, 'Read-only refresh preserves the stored approval object')
  assert.equal(state.writes.length, 0)
  await page.screenshot({ path: `${output}/s5-step-scope-1440.png`, scale: 'css', animations: 'disabled' })

  const changed = structuredClone(task.blocking)
  changed.interrupt_id = 's5-step-interrupt-2'
  changed.approval_scope.fingerprint = `sha256:${'b'.repeat(64)}`
  changed.approval_scope.targets[0].command = 'python -m pytest tests/test_changed_scope.py -k explicitly_reviewed_new_object'
  fixture.controls.nextStepBlocking = changed
  await page.getByRole('button', { name: '批准并继续', exact: true }).click()
  await page.getByText('版本冲突', { exact: true }).waitFor()
  assert.equal(state.writes.length, 1)
  assert.deepEqual(state.writes[0].body, { approved: true, interrupt_id: 's5-step-interrupt-1', approval_fingerprint: fixture.approvalScope.fingerprint })
  await page.getByRole('button', { name: '核对状态', exact: true }).click()
  await page.getByText(changed.approval_scope.targets[0].command, { exact: true }).waitFor()
  assert.equal(state.writes.length, 1, 'Checking a changed object does not approve it')
  await page.setViewportSize({ width: 390, height: 844 })
  const geometry = await page.evaluate(() => ({ page: document.documentElement.scrollWidth, viewport: innerWidth }))
  assert.ok(geometry.page <= geometry.viewport + 1, 'Complete commands stay in a controlled panel on narrow screens')
  await page.screenshot({ path: `${output}/s5-step-scope-390.png`, scale: 'css', animations: 'disabled' })
  await page.getByRole('button', { name: '批准并继续', exact: true }).click()
  await page.getByText('请求已提交，等待服务端确认', { exact: true }).waitFor()
  assert.equal(state.writes.length, 2)
  assert.deepEqual(state.writes[1].body, { approved: true, interrupt_id: changed.interrupt_id, approval_fingerprint: changed.approval_scope.fingerprint })
  assert.equal(await page.locator('#timeline-sandbox_runner').getAttribute('data-status'), 'waiting_user')

  task.blocking = { ...changed, interrupt_id: 's5-legacy-interrupt', approval_scope: null, approval_unavailable_reason: '历史审批记录缺少完整操作对象，无法核对。可以拒绝，或返回计划重新规划。' }
  await page.reload()
  await page.getByText(task.blocking.approval_unavailable_reason, { exact: true }).waitFor()
  assert.equal(await page.getByRole('button', { name: '批准并继续', exact: true }).count(), 0)
  await page.screenshot({ path: `${output}/s5-step-scope-unavailable-390.png`, scale: 'css', animations: 'disabled' })
  await page.getByRole('button', { name: '拒绝', exact: true }).click()
  await page.getByRole('heading', { name: /执行失败$/ }).waitFor()
  await page.getByRole('link', { name: '返回计划', exact: true }).waitFor()
  assert.equal(state.writes.length, 3)
  assert.equal(state.writes[2].body.approved, false)
  assert.equal(state.writes[2].body.interrupt_id, 's5-legacy-interrupt')
  fixture.controls.taskRead = 503
  await page.reload()
  await page.getByRole('button', { name: /重试|重新加载/ }).first().waitFor()
  assert.equal(await page.getByRole('button', { name: '批准并继续', exact: true }).count(), 0)
  assert.equal(state.writes.length, 3)
  assert.ok(state.writes.every(write => write.path.endsWith('/steps/sandbox_runner/approve')))
  state.diagnostics = { internalActionEnumCount, fullObjectAndConflictFlowCompleted: true, writes: state.writes.length }
  assert.equal(internalActionEnumCount, 0, 'Internal action enum does not occupy user-facing approval copy')
  return { fullObjectsBeforeApproval: true, commandType, refreshReadOnly: true, staleObjectRejected: true, explicitNewObjectApproval: true, unavailableCannotApprove: true, readFailureCannotApprove: true, acceptedNotComplete: true, geometry, writes: 3 }
}
