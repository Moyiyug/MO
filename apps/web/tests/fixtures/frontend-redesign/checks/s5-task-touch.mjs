import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function taskTouch(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  assert.ok(await page.evaluate(() => matchMedia('(pointer:coarse)').matches))
  const results = []
  const failures = []
  for (const width of [320, 390, 768, 1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 900 })
    for (const path of ['/tasks', '/tasks/new', '/tasks/s5-clarify/plan', '/tasks/s5-candidates/plan', '/tasks/s5-workflow/workflow']) {
      await page.goto(`${state.baseURL}${path}`)
      const scope = path === '/tasks' ? page.locator('.mo-tasks-page') : path === '/tasks/new' ? page.locator('#task-create-form') : page.locator('.m3-task')
      await scope.waitFor()
      if (path.endsWith('/workflow')) await page.waitForFunction(() => document.getElementById('timeline-sandbox_runner')?.dataset.status === 'waiting_user')
      else if (path.endsWith('/plan')) await page.getByRole('button', { name: path.includes('clarify') ? '提交澄清' : /^确认调研仓库/ }).first().waitFor()
      const targets = await inspectTouchTargets(page, scope, 'a.mo-task-stage-link')
      const geometry = await scope.evaluate(element => ({ width: element.clientWidth, scroll: element.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
      if (targets.failures.length) failures.push({ width, path, targets: targets.failures })
      if (geometry.page > geometry.viewport + 1 || geometry.scroll > geometry.width + 1) failures.push({ width, path, geometry })
      results.push({ width, path, geometry, targets: targets.targets })
      if ([390, 1440].includes(width) && path.endsWith('/workflow')) await page.screenshot({ path: `${output}/s5-workflow-pending-${width}.png`, scale: 'css', animations: 'disabled' })
    }
  }
  state.diagnostics = { results, failures }
  assert.equal(failures.length, 0, JSON.stringify(failures))
  assert.equal(state.writes.length, 0)
  return { coarsePointerEmulation: true, surfaces: results.length, results, writes: 0 }
}
