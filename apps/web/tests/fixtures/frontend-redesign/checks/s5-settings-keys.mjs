import assert from 'node:assert/strict'
import { installSettingsFlows } from '../settingsFlows.mjs'

export default async function settingsKeys(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installSettingsFlows(page)
  await page.goto(`${state.baseURL}/settings/keys`)
  const row = page.locator('[data-provider="deepseek"]')
  await row.waitFor()
  assert.equal(await row.locator('input:visible').count(), 0, 'Configured providers begin as compact status rows')
  await row.locator('button,summary').filter({ hasText: /^管理$/ }).click()
  const input = row.getByLabel('替换为新的 API Key', { exact: true })
  await input.waitFor()
  assert.equal(await input.inputValue(), '', 'Never prefill the previous secret')
  assert.equal(await input.getAttribute('type'), 'password')
  const synthetic = 'fixture-ui-only-key-1234'
  await input.fill(synthetic)
  await row.getByRole('button', { name: '显示 Key', exact: true }).click()
  assert.equal(await input.getAttribute('type'), 'text')
  await row.getByRole('button', { name: '隐藏 Key', exact: true }).click()
  fixture.controls.write = 503
  await row.getByRole('button', { name: '保存', exact: true }).click()
  await row.getByText(/保存失败|无法确认|结果待核对/).first().waitFor()
  assert.equal(await input.inputValue(), synthetic)
  assert.equal(state.writes.length, 1)
  const persisted = await page.evaluate(secret => [...Object.values(localStorage), ...Object.values(sessionStorage)].some(value => value.includes(secret)), synthetic)
  assert.equal(persisted, false, 'Secret draft cannot be stored in browser persistence')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-settings-key-failure-390.png`, scale: 'css', animations: 'disabled' })
  await page.goto(`${state.baseURL}/settings/network`)
  await page.goto(`${state.baseURL}/settings/keys`)
  await row.waitFor()
  await row.locator('button,summary').filter({ hasText: /^管理$/ }).click()
  assert.equal(await input.inputValue(), '', 'Secret does not survive navigation')
  assert.equal(await input.getAttribute('type'), 'password')
  assert.equal(state.writes.length, 1, 'Navigation cannot repeat the failed write')
  return { configuredInitiallyCompact: true, oldSecretNeverLoaded: true, failureRetainsLocalDraft: true, noSecretPersistence: true, navigationClearsSecret: true, writes: 1 }
}
