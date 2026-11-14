import assert from 'node:assert/strict'
import { installSettingsFlows } from '../settingsFlows.mjs'

export default async function settingsKeyCapabilities(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installSettingsFlows(page)
  await page.goto(`${state.baseURL}/settings/keys`)
  await page.locator('[data-provider="deepseek"]').waitFor()
  const rows = page.locator('[data-provider]')
  assert.equal(await rows.count(), 7, 'All actual backend providers remain accessible')
  const tavily = page.locator('[data-provider="tavily"]')
  assert.equal(await tavily.getByRole('button', { name: /测试/ }).count(), 0, 'Non-testable providers do not offer a fake test')

  const row = page.locator('[data-provider="deepseek"]')
  await row.locator('button,summary').filter({ hasText: /^管理$/ }).click()
  await row.getByRole('button', { name: /清除.*配置|删除.*Key|清除.*Key/ }).click()
  const dialog = page.getByRole('dialog')
  await dialog.waitFor()
  await dialog.getByText(/环境变量/).first().waitFor()
  const confirmed = page.waitForResponse(response => response.request().method() === 'DELETE' && response.url().endsWith('/api/settings/api-keys/deepseek'))
  await dialog.getByRole('button', { name: /^清除|^确认|^删除/ }).click()
  await confirmed
  await row.getByText(/环境变量/).first().waitFor()
  assert.equal(fixture.providers.find(item => item.provider === 'deepseek').source, 'env')
  assert.equal(fixture.providers.find(item => item.provider === 'deepseek').configured, true, 'Removing saved override falls back to configured env value')
  assert.equal(state.writes.length, 1)
  assert.equal(state.writes[0].method, 'DELETE')
  await page.screenshot({ path: `${output}/s5-settings-key-env-fallback-1440.png`, scale: 'css', animations: 'disabled' })
  return { providers: 7, testableCapabilityRespected: true, clearConsequenceVisible: true, envFallbackVisible: true, writes: 1 }
}
