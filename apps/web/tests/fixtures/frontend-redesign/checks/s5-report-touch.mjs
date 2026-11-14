import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function reportTouch(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  await installResearchFlows(page)
  const results = []
  assert.ok(await page.evaluate(() => matchMedia('(pointer:coarse)').matches))
  for (const width of [320, 390, 768, 1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 900 })
    for (const route of ['report?version=2', 'report/problem_framing?version=1']) {
      await page.goto(`${state.baseURL}/tasks/s5-report/${route}`)
      await page.getByRole('combobox', { name: '选择报告版本', exact: true }).waitFor()
      if (!route.includes('/')) await page.getByRole('article', { name: '研究报告正文', exact: true }).waitFor()
      else await page.getByRole('heading', { name: '问题界定', exact: true }).first().waitFor()
      const scope = page.locator('.m3-task')
      const targets = await inspectTouchTargets(page, scope, 'a.mo-task-stage-link, a.mo-report-toc-link, .mo-report-section-mobile a')
      const geometry = await scope.evaluate(element => ({ width: element.clientWidth, scroll: element.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
      results.push({ width, route, geometry, targets: targets.targets, failures: targets.failures })
      if ([390, 1440].includes(width)) await page.screenshot({ path: `${output}/s5-report-${route.includes('/') ? 'section' : 'overview'}-${width}.png`, scale: 'css', animations: 'disabled' })
    }
  }
  const failures = results.filter(item => item.failures.length || item.geometry.page > item.geometry.viewport + 1 || item.geometry.scroll > item.geometry.width + 1)
  assert.equal(failures.length, 0, JSON.stringify(failures.map(({ width, route, geometry, failures: targetFailures }) => ({ width, route, geometry, targetFailures }))))
  assert.equal(state.writes.length, 0)
  return { results, surfaces: results.length, coarsePointerEmulation: true, writes: 0 }
}
