import assert from 'node:assert/strict'
import { installSettingsFlows } from '../settingsFlows.mjs'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

export default async function visualSmoke(page, { output }) {
  const state = page.__frontendAcceptance
  await installSettingsFlows(page)
  await installTaskFlows(page)
  await installResearchFlows(page)
  const surfaces = []
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    for (const [name, path, ready] of [
      ['keys', '/settings/keys', '#settings-keys .m3-key-row'],
      ['network', '/settings/network', '.m3-settings-connection'],
      ['memory', '/settings/memory', '.m3-mem-list > li'],
      ['report', '/tasks/s5-report/report?version=2', 'article[aria-label="研究报告正文"]'],
      ['section', '/tasks/s5-report/report/conclusion?version=2', 'article[aria-label="报告章节正文"]'],
    ]) {
      await page.goto(`${state.baseURL}${path}`)
      await page.locator(ready).first().waitFor()
      await settleReadingSurface(page)
      const geometry = await page.evaluate(() => ({ content: document.documentElement.scrollWidth, viewport: innerWidth }))
      assert.ok(geometry.content <= geometry.viewport + 1, `${name} ${width}: ${JSON.stringify(geometry)}`)
      if (name === 'keys') {
        const manage = page.locator('.m3-key-manage').filter({ has: page.locator('summary', { hasText: '管理密钥' }) }).first()
        assert.equal(await manage.getAttribute('open'), null)
        await manage.locator('summary').click()
        assert.equal(await manage.locator('input').isVisible(), true)
        await manage.locator('summary').click()
      }
      await page.screenshot({ path: `${output}/visual-${name}-${width}.png`, scale: 'css', animations: 'disabled' })
      surfaces.push({ name, width, geometry })
    }
  }
  assert.equal(state.writes.length, 0)
  return { surfaces, keyManagementDisclosure: true, writes: 0 }
}
