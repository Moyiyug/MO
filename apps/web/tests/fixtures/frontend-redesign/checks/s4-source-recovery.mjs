import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function sourceRecovery(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  fixture.controls.createWrite = 'lost'
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/repro`)
  await page.getByRole('textbox', { name: '仓库地址', exact: true }).fill('https://github.com/fixture/source-lost')
  await page.getByRole('button', { name: '预览来源', exact: true }).click()
  await page.getByRole('button', { name: '确认此来源', exact: true }).click()
  const draft = '响应丢失后仍保留的目标，不应自动再创建。'
  await page.locator('#repro-notes').fill(draft)
  await page.getByTestId('repro-start').click()
  await page.getByRole('button', { name: '核对历史记录', exact: true }).waitFor()
  assert.equal(await page.locator('#repro-notes').inputValue(), draft)
  assert.equal(await page.getByTestId('repro-start').isEnabled(), false)
  await page.getByRole('button', { name: '核对历史记录', exact: true }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/s4-source-unknown-390.png`, scale: 'css', animations: 'disabled' })
  fixture.controls.listRead = 503
  await page.getByRole('button', { name: '核对历史记录', exact: true }).click()
  const history = page.getByRole('region', { name: '历史记录', exact: true })
  await history.getByRole('button', { name: '重试', exact: true }).waitFor()
  assert.equal(await history.getByRole('button', { name: '返回草稿并允许新建', exact: true }).count(), 0)
  fixture.controls.listRead = 200
  await history.getByRole('button', { name: '重试', exact: true }).click()
  await history.getByTestId('repro-run-link').filter({ hasText: '离线新建复现' }).waitFor()
  const before = state.writes.length
  await page.getByRole('navigation', { name: '复现工作台视图', exact: true }).getByRole('link', { name: '新建复现', exact: true }).click()
  await page.locator('#repro-notes').waitFor()
  assert.equal(await page.locator('#repro-notes').inputValue(), draft)
  assert.equal(await page.getByTestId('repro-start').isEnabled(), false)
  assert.equal(state.writes.length, before)
  assert.equal(fixture.controls.created, 1)
  return { acceptedLostResult: true, failedReconciliationCannotUnlock: true, historyShowsAcceptedAttempt: true, draftSurvivesHistory: true, noAutomaticResubmit: true }
}
