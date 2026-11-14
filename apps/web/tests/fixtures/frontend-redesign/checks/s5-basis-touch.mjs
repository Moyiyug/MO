import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function basisTouch(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  await installResearchFlows(page)
  assert.ok(await page.evaluate(() => matchMedia('(pointer:coarse)').matches))
  const results = []
  for (const width of [320, 390, 768, 1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 900 })
    for (const route of ['basis?tab=evidence', 'artifacts?artifact=research_brief&version=1', 'evidence?reportVersion=1&section=conclusion&evidence=s5-evidence-old', 'comparison']) {
      await page.goto(`${state.baseURL}/tasks/s5-report/${route}`)
      if (route.startsWith('artifacts')) await page.getByRole('combobox', { name: '选择产物版本', exact: true }).waitFor()
      else if (route === 'comparison') await page.getByRole('heading', { name: '场景与取舍', exact: true }).waitFor()
      else if (route.startsWith('evidence?')) await page.getByRole('link', { name: '在报告中查看', exact: true }).waitFor()
      else await page.getByRole('list', { name: '证据列表', exact: true }).waitFor()
      const scope = page.locator('.m3-task')
      const targets = await inspectTouchTargets(page, scope, 'a.mo-task-stage-link')
      const geometry = await scope.evaluate(element => ({ width: element.clientWidth, scroll: element.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
      if (route.startsWith('artifacts') && width >= 1440) {
        const readingWidth = await page.locator('.m3-art-reading').evaluate(element => element.getBoundingClientRect().width)
        assert.ok(readingWidth >= 680 && readingWidth <= 760, `Available desktop reading area must not shrink to its short content: ${readingWidth}`)
      }
      results.push({ width, route, geometry, targets: targets.targets, failures: targets.failures })
      if ([390, 1440].includes(width)) await page.screenshot({ path: `${output}/s5-basis-${route.split('?')[0]}-${width}.png`, scale: 'css', animations: 'disabled' })
    }
  }
  const failures = results.filter(item => item.failures.length || item.geometry.page > item.geometry.viewport + 1 || item.geometry.scroll > item.geometry.width + 1)
  assert.equal(failures.length, 0, JSON.stringify(failures.map(({ width, route, geometry, failures: targetFailures }) => ({ width, route, geometry, targetFailures }))))
  assert.equal(state.writes.length, 0)
  return { legacyRoutesPreserved: true, coarsePointerEmulation: true, surfaces: results.length, results, writes: 0 }
}
