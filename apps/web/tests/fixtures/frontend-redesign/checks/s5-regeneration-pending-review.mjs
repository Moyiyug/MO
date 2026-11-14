import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

// This checks the client's response to a real server error contract. The
// fixture precomputes its eventual receipt; it is not a server concurrency test.
export default async function regenerationPendingReview(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const fixture = await installResearchFlows(page)
  Object.assign(fixture.controls, { readerContract: 'reader-support-v2', latestVersion: 3, regenerate: 'lost' })
  await page.goto(`${state.baseURL}/tasks/s5-report/artifacts?artifact=decision_memo&version=2`)
  await page.getByRole('button', { name: '定向再生成', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '定向再生成决策备忘', exact: true })
  const feedback = '保留正在核对的原请求，不得因尚未完成而另起一次生成。'
  const input = dialog.getByRole('textbox', { name: '再生成反馈', exact: true })
  await input.fill(feedback)
  await dialog.getByRole('button', { name: '预览再生成计划', exact: true }).click()
  await dialog.getByRole('region', { name: '再生成预览', exact: true }).waitFor()
  await dialog.getByRole('button', { name: '批准再生成计划', exact: true }).click()
  await page.waitForFunction(() => [...document.querySelectorAll('[role="dialog"] button')].some(button => button.textContent.trim() === '执行再生成' && !button.disabled))
  await dialog.getByRole('button', { name: '执行再生成', exact: true }).click()
  const check = dialog.getByRole('button', { name: '核对本次执行结果', exact: true })
  await check.waitFor()
  const original = structuredClone(state.writes[2].body)
  fixture.controls.regenerateReview = true
  const response = page.waitForResponse(item => item.url().endsWith('/artifacts/decision_memo/regenerate') && item.status() === 409)
  await check.click()
  await response
  await settleReadingSurface(page)
  assert.equal(state.writes.length, 4)
  assert.deepEqual(state.writes[3].body, original)
  assert.equal(await dialog.getByRole('button', { name: '核对最新版本并保留反馈', exact: true }).count(), 0, 'An unfinished accepted request cannot be rebased into a new paid request')
  assert.equal(await input.isDisabled(), true)
  assert.equal(await input.inputValue(), feedback)
  assert.equal(await dialog.getByRole('button', { name: '放弃本次反馈', exact: true }).isDisabled(), true)
  await check.waitFor()
  await dialog.getByRole('button', { name: '关闭并保留反馈', exact: true }).click()
  await dialog.waitFor({ state: 'hidden' })
  await page.getByRole('navigation', { name: '依据分类', exact: true }).getByRole('link', { name: /证据/ }).click()
  await page.waitForURL('**/tasks/s5-report/evidence?*')
  await page.goBack()
  await page.waitForURL('**/tasks/s5-report/artifacts?*')
  await page.getByRole('button', { name: '继续本次再生成', exact: true }).click()
  await check.waitFor()
  assert.equal(await input.inputValue(), feedback)
  assert.equal(await input.isDisabled(), true)
  assert.equal(await dialog.getByRole('button', { name: '核对最新版本并保留反馈', exact: true }).count(), 0)
  assert.equal(state.writes.length, 4, 'Route return does not create a fresh attempt')
  fixture.controls.regenerateReview = false
  fixture.controls.regenerate = 422
  const rejectedReconcile = page.waitForResponse(item => item.url().endsWith('/artifacts/decision_memo/regenerate') && item.status() === 422)
  await check.click()
  await rejectedReconcile
  await settleReadingSurface(page)
  assert.equal(state.writes.length, 5)
  assert.deepEqual(state.writes[4].body, original)
  assert.equal(await input.isDisabled(), true)
  assert.equal(await dialog.getByRole('button', { name: '放弃本次反馈', exact: true }).isDisabled(), true, 'A later rejected reconciliation is not a receipt for the earlier unknown request')
  assert.equal(await dialog.getByRole('button', { name: '核对最新版本并保留反馈', exact: true }).count(), 0)
  await check.waitFor()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-regeneration-pending-review-390.png`, scale: 'css', animations: 'disabled' })
  fixture.controls.regenerateReview = false
  fixture.controls.regenerate = 200
  await check.click()
  await page.waitForFunction(() => new URL(location.href).searchParams.get('version') === '3')
  assert.equal(state.writes.length, 6)
  assert.deepEqual(state.writes[5].body, original)
  assert.equal(fixture.controls.latestVersion, 4)
  assert.equal(fixture.artifacts.decision_memo.length, 3)
  return { unfinished409RetainsFrozenRequest: true, rejected422ReconcileCannotClearUnknown: true, noRebaseOrDiscard: true, lockSurvivesRealRouteReturn: true, exactReplayEventuallyRecovers: true, writes: 6 }
}
