import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { addReproRecords } from '../reproRecords.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function recordsTouch(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  addReproRecords(fixture)
  assert.ok(await page.evaluate(() => matchMedia('(pointer:coarse)').matches), 'Run with --touch')
  const results = []
  for (const width of [320, 390, 768, 1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 900 })
    for (const run of ['s4-records', 's4-test-verified']) {
      await page.goto(`${state.baseURL}/repro/${run}`)
      for (const name of ['结果与证据', '运行记录']) {
        await page.getByRole('tab', { name, exact: true }).click()
        const scope = page.getByTestId('repro-workbench')
        const { targets, failures } = await inspectTouchTargets(page, scope)
        const geometry = await scope.evaluate(element => ({ width: element.clientWidth, scroll: element.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
        assert.equal(failures.length, 0, `Touch controls ${width}/${run}/${name}: ${JSON.stringify(failures)}`)
        assert.ok(geometry.scroll <= geometry.width + 1 && geometry.page <= geometry.viewport + 1, `Overflow ${JSON.stringify({ width, run, name, geometry })}`)
        results.push({ width, run, tab: name, geometry, targets })
        if ([390, 1440].includes(width)) await page.screenshot({ path: `${output}/${run}-${name === '运行记录' ? 'records' : 'results'}-${width}.png`, scale: 'css', animations: 'disabled' })
      }
    }
    await page.goto(`${state.baseURL}/repro/s4-records#repro-step-failure-no-metric`)
    const step = page.locator('#repro-step-failure-no-metric')
    await step.getByRole('button', { name: '完整 stdout', exact: true }).waitFor()
    const { targets, failures } = await inspectTouchTargets(page, page.getByTestId('repro-workbench'))
    assert.equal(failures.length, 0, `Expanded step touch controls ${width}: ${JSON.stringify(failures)}`)
    results.push({ width, run: 's4-records', tab: 'expanded-step', targets })
  }
  assert.equal(state.writes.length, 0)
  return { surfaces: results.length, results, noWrites: true }
}
