import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function homeTouch(page, { output }) {
  const state = page.__frontendAcceptance
  await installReproFlows(page)
  assert.ok(await page.evaluate(() => matchMedia('(pointer:coarse)').matches), 'Run with --touch')
  const results = []
  async function inspect(width, view) {
    const scope = page.getByTestId('repro-home')
    const { targets, failures } = await inspectTouchTargets(page, scope)
    const geometry = await scope.evaluate(element => ({ width: element.clientWidth, scroll: element.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
    assert.equal(failures.length, 0, `Touch controls ${width}/${view}: ${JSON.stringify(failures)}`)
    assert.ok(geometry.scroll <= geometry.width + 1 && geometry.page <= geometry.viewport + 1, `Overflow ${JSON.stringify({ width, view, geometry })}`)
    if (view === 'source' && [390, 1440].includes(width)) {
      const action = await page.getByRole('button', { name: '预览来源', exact: true }).boundingBox()
      assert.ok(action && action.y >= 0 && action.y + action.height <= page.viewportSize().height - (width < 600 ? 96 : 0), 'Source and primary action should share the initial viewport')
    }
    results.push({ width, view, geometry, targets })
    if ([390, 1440].includes(width)) await page.screenshot({ path: `${output}/s4-home-${view}-${width}.png`, scale: 'css', animations: 'disabled' })
  }
  for (const width of [320, 390, 768, 1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 900 })
    await page.goto(`${state.baseURL}/repro`)
    await page.getByRole('textbox', { name: '仓库地址', exact: true }).waitFor()
    await inspect(width, 'source')
    await page.getByRole('textbox', { name: '仓库地址', exact: true }).fill(`https://github.com/fixture/source-${width}`)
    await page.getByRole('button', { name: '预览来源', exact: true }).click()
    await page.getByRole('button', { name: '确认此来源', exact: true }).waitFor()
    await inspect(width, 'preview')
    await page.getByRole('button', { name: '确认此来源', exact: true }).click()
    await page.locator('#repro-notes').waitFor()
    await inspect(width, 'goals')
    await page.goto(`${state.baseURL}/repro?view=history`)
    await page.getByTestId('repro-run-link').first().waitFor()
    await inspect(width, 'history')
  }
  assert.equal(state.writes.length, 6)
  assert.ok(state.writes.every(item => item.path.endsWith('/sources/preview')))
  return { coarsePointerEmulation: true, surfaces: results.length, results, onlyExplicitPreviewRequests: true }
}
