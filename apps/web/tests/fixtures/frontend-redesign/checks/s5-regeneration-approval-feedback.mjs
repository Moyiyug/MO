import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'

export default async function regenerationApprovalFeedback(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const fixture = await installResearchFlows(page)
  Object.assign(fixture.controls, { readerContract: 'reader-support-v2', latestVersion: 3, preview: 'lost', previewApprove: 'lost' })
  await page.goto(`${state.baseURL}/tasks/s5-report/artifacts?artifact=decision_memo&version=2`)
  await page.getByRole('button', { name: '定向再生成', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '定向再生成决策备忘', exact: true })
  const feedback = dialog.getByRole('textbox', { name: '再生成反馈', exact: true })
  await feedback.fill('保留既有证据，明确条件与适用范围。')
  await dialog.getByRole('button', { name: '预览再生成计划', exact: true }).click()
  const check = dialog.getByRole('button', { name: '核对本次计划状态', exact: true })
  await check.waitFor()
  assert.equal(state.writes.length, 1)
  assert.equal(fixture.regenerationPlans.size, 1)
  const previewBody = structuredClone(state.writes[0].body)
  fixture.controls.preview = 200
  await check.click()
  await dialog.getByRole('region', { name: '再生成预览', exact: true }).waitFor()
  assert.equal(state.writes.length, 2)
  assert.deepEqual(state.writes[1].body, previewBody)
  assert.equal(fixture.regenerationPlans.size, 1)
  assert.equal(await dialog.getByRole('button', { name: '执行再生成', exact: true }).isDisabled(), true)
  await dialog.getByRole('button', { name: '批准再生成计划', exact: true }).click()
  await check.waitFor()
  assert.equal(state.writes.length, 3)
  assert.equal(await dialog.getByRole('button', { name: '执行再生成', exact: true }).isDisabled(), true, 'Unknown approval cannot unlock execution')
  const approvalBody = structuredClone(state.writes[2].body)
  fixture.controls.previewApprove = 200
  await check.click()
  await page.waitForFunction(() => [...document.querySelectorAll('[role="dialog"] button')].some(button => button.textContent.trim() === '执行再生成' && !button.disabled))
  assert.equal(state.writes.length, 4)
  assert.deepEqual(state.writes[3].body, approvalBody)
  assert.equal(await feedback.inputValue(), '保留既有证据，明确条件与适用范围。')
  assert.equal(fixture.artifacts.decision_memo.length, 2)
  assert.equal(fixture.controls.latestVersion, 3)
  assert.ok(state.writes.every(write => !write.path.endsWith('/regenerate')))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-regeneration-approved-390.png`, scale: 'css', animations: 'disabled' })
  return { unknownPreviewAndApprovalRequireExplicitCheck: true, exactRequestsReplayed: true, feedbackRetained: true, approvalDoesNotExecute: true, writes: 4 }
}
