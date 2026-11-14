import assert from 'node:assert/strict'
import { installSettingsFlows } from '../settingsFlows.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function settingsTouch(page, { output }) {
  const state = page.__frontendAcceptance
  await installSettingsFlows(page)
  assert.ok(await page.evaluate(() => matchMedia('(pointer:coarse)').matches))
  const results = []
  for (const width of [320, 390, 768, 1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 900 })
    for (const section of ['learning', 'memory', 'keys', 'network', 'models', 'routes', 'permissions', 'sandbox', 'data', 'about']) {
      await page.goto(`${state.baseURL}/settings/${section}`)
      const content = page.locator(`#settings-${section}`)
      await content.waitFor()
      const scope = page.locator('.m3-settings')
      const targets = await inspectTouchTargets(page, scope)
      const geometry = await scope.evaluate(element => ({ width: element.clientWidth, scroll: element.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
      assert.equal(targets.failures.length, 0, `${width}/${section} touch: ${JSON.stringify(targets.failures)}`)
      assert.ok(geometry.page <= geometry.viewport + 1 && geometry.scroll <= geometry.width + 1, `${width}/${section} overflow: ${JSON.stringify(geometry)}`)
      if (['models', 'routes', 'permissions', 'sandbox', 'data', 'about'].includes(section)) assert.equal(await content.locator('input,select,textarea,[role="switch"]').count(), 0, 'Read-only pages do not invent editable settings')
      results.push({ width, section, geometry, targets: targets.targets })
      if ([390, 1440].includes(width)) await page.screenshot({ path: `${output}/s5-settings-${section}-${width}.png`, scale: 'css', animations: 'disabled' })
    }
  }
  assert.equal(state.writes.length, 0)
  return { allTenDirectRoutes: true, coarsePointerEmulation: true, readOnlyCapabilitiesRemainReadOnly: true, surfaces: results.length, results, writes: 0 }
}
