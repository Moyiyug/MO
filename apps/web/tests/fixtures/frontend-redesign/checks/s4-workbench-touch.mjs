import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

// Pending T10 browser gate: uses only offline response objects and real UI input.
export default async function workbenchTouch(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  assert.ok(await page.evaluate(() => matchMedia('(pointer:coarse)').matches), 'Run with --touch')
  const results = []
  for (const width of [320, 390, 768, 1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 900 })
    for (const status of ['awaiting_approval', 'needs_user', 'done']) {
      await page.goto(`${state.baseURL}/repro/s4-${status}`)
      const tabs = page.getByRole('tablist', { name: '复现工作台内容', exact: true })
      await tabs.waitFor()
      for (const name of ['概览', '运行记录', '结果与证据']) {
        await tabs.getByRole('tab', { name, exact: true }).click()
        const scope = page.getByTestId('repro-workbench')
        const { targets, failures } = await inspectTouchTargets(page, scope)
        const geometry = await scope.evaluate(element => ({ width: element.clientWidth, scroll: element.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }))
        assert.equal(failures.length, 0, `Touch controls ${width}/${status}/${name}: ${JSON.stringify(failures)}`)
        assert.ok(geometry.scroll <= geometry.width + 1 && geometry.page <= geometry.viewport + 1, `Overflow ${JSON.stringify({ width, status, name, geometry })}`)
        results.push({ width, status, tab: name, geometry, targets })
      }
      if (status === 'needs_user') {
        await tabs.getByRole('tab', { name: '概览', exact: true }).click()
        const card = page.locator('#repro-pending-questions')
        await card.waitFor()
        await page.getByRole('tabpanel', { name: '概览', exact: true }).evaluate(async element => {
          await element.ownerDocument.fonts.ready
          await Promise.all(element.getAnimations({ subtree: true }).filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => {})))
        })
        const rect = await card.boundingBox()
        assert.ok(rect && rect.y >= 0 && rect.y < page.viewportSize().height - (width < 600 ? 96 : 0), 'Current decision starts in first viewport after20 steps')
        assert.equal(await card.getByRole('radio', { checked: true }).count(), 0, 'Scale has no preselected answer')
        if (width === 390) {
          const submit = await card.getByRole('button', { name: '提交回答并继续', exact: true }).boundingBox()
          assert.ok(submit && submit.y >= 0 && submit.y + submit.height <= 748, `Ordinary two-choice decision stays above bottom navigation: ${JSON.stringify(submit)}`)
        }
        const focus = await page.evaluate(() => ({ tag: document.activeElement.tagName, text: document.activeElement.textContent }))
        assert.doesNotMatch(focus.text ?? '', /^允许/)
        if ([390, 1440].includes(width)) await page.screenshot({ path: `${output}/s4-workbench-current-action-${width}.png`, scale: 'css', animations: 'disabled' })
      }
    }
  }
  assert.equal(state.writes.length, 0)
  assert.ok(fixture.runs['s4-needs_user'].steps.length >= 20)
  return { coarsePointerEmulation: true, results, surfaces: results.length, twentyStepsBeforeDecision: true, noWrites: true }
}
