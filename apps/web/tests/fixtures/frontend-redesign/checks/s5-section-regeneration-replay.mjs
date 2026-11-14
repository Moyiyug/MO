import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

// Prepared for the T15 shared three-action contract; reconcile final UI names
// before accepting this check. The fake server never invokes a model.
export default async function sectionRegenerationReplay(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const fixture = await installResearchFlows(page)
  Object.assign(fixture.controls, { readerContract: 'reader-support-v2', quality: 'supported', regenerate: 'delayedLost' })
  const history = JSON.stringify(fixture.artifacts.decision_memo)
  await page.goto(`${state.baseURL}/tasks/s5-report/report/conclusion?version=2`)
  await page.getByRole('button', { name: '定向再生成本节', exact: true }).click()
  let dialog = page.getByRole('dialog', { name: '定向再生成结论与范围', exact: true })
  const feedback = '只澄清本节固定输入和运行证据边界，保留其他研究范围。'
  await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).fill(feedback)
  await dialog.getByRole('button', { name: '预览再生成计划', exact: true }).click()
  await dialog.getByRole('region', { name: '再生成预览', exact: true }).waitFor()
  await dialog.getByRole('button', { name: '批准再生成计划', exact: true }).click()
  await page.waitForFunction(() => [...document.querySelectorAll('[role="dialog"] button')].some(button => button.textContent.trim() === '执行再生成' && !button.disabled))
  assert.equal(fixture.controls.latestVersion, 2)
  assert.equal(state.writes.length, 2)
  assert.ok(state.writes.every(write => !write.path.endsWith('/regenerate')))
  const accepted = new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error('Section request was not accepted by fixture')), 10000)
    fixture.controls.onRegenerateAccepted = () => { clearTimeout(timeout); resolve() }
  })
  await dialog.getByRole('button', { name: '执行再生成', exact: true }).click()
  await accepted
  const original = structuredClone(state.writes[2])
  assert.equal(original.body.base_version, 2)
  assert.match(original.path, /report\/sections\/conclusion\/regenerate$/)
  await dialog.getByRole('button', { name: '关闭并保留反馈', exact: true }).click()
  await dialog.waitFor({ state: 'hidden' })
  await page.getByRole('navigation', { name: '任务阶段', exact: true }).getByRole('link', { name: /^依据，/ }).click()
  await page.waitForURL('**/tasks/s5-report/basis*')
  const failed = page.waitForEvent('requestfailed', request => new URL(request.url()).pathname === original.path)
  fixture.controls.releaseRegenerate()
  await failed
  await page.waitForLoadState('networkidle')
  assert.equal(new URL(page.url()).pathname, '/tasks/s5-report/basis', 'Late section result cannot navigate away from the current page')
  assert.equal(state.writes.length, 3)
  await page.goBack()
  await page.waitForURL('**/report/conclusion?version=2')
  await page.getByRole('button', { name: /^继续本.*再生成$/ }).click()
  dialog = page.getByRole('dialog', { name: '定向再生成结论与范围', exact: true })
  assert.equal(await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).inputValue(), feedback)
  await page.setViewportSize({ width: 390, height: 844 })
  const check = dialog.getByRole('button', { name: '核对本次执行结果', exact: true })
  await check.waitFor()
  await settleReadingSurface(page)
  await page.screenshot({ path: `${output}/s5-section-unknown-return-390.png`, scale: 'css', animations: 'disabled' })
  fixture.controls.regenerate = 200
  await check.click()
  await page.waitForFunction(() => new URL(location.href).searchParams.get('version') === '3')
  assert.equal(state.writes.length, 4)
  assert.deepEqual(state.writes[3].body, original.body)
  assert.equal(state.writes[3].path, original.path)
  assert.equal(fixture.controls.latestVersion, 3)
  assert.equal(fixture.artifacts.decision_memo.length, 3)
  assert.equal(JSON.stringify(fixture.artifacts.decision_memo.slice(0, 2)), history)
  return { explicitThreeActions: true, pendingRouteDepartureRetainsIdentity: true, lateResponseDoesNotNavigate: true, exactReplayCreatesNoExtraVersion: true, historyImmutable: true, writes: 4 }
}
