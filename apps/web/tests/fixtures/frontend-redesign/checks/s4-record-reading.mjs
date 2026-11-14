import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function recordReading(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  Object.assign(fixture.runs['s4-running'], { steps: structuredClone(state.data.run.steps), timeline: structuredClone(state.data.run.timeline) })
  const results = []
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await page.goto(`${state.baseURL}/repro/s4-running`)
    await page.getByRole('tab', { name: '运行记录', exact: true }).click()
    const log = page.getByTestId('repro-log')
    await log.waitFor()
    await page.getByRole('tabpanel', { name: '运行记录', exact: true }).evaluate(async element => {
      await element.ownerDocument.fonts.ready
      await Promise.all(element.getAnimations({ subtree: true }).filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => {})))
    })
    const bounds = await log.boundingBox()
    results.push({ width, bounds, viewportBottom: width === 390 ? 748 : 900 })
    await page.screenshot({ path: `${output}/s4-record-reading-${width}.png`, scale: 'css', animations: 'disabled' })
  }
  state.diagnostics = results
  assert.ok(results.every(item => item.bounds && item.bounds.y >= 0 && item.bounds.y < item.viewportBottom - 48), `Twenty unique step records must not push readable output out of the initial records viewport: ${JSON.stringify(results)}`)
  assert.equal(state.writes.length, 0)
  return { results, twentyUniqueSteps: true, noWrites: true }
}
