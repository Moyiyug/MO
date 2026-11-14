import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function workbenchMotion(page) {
  const state = page.__frontendAcceptance
  await installReproFlows(page)
  const results = []
  for (const preference of ['no-preference', 'reduce']) {
    await page.emulateMedia({ reducedMotion: preference })
    await page.goto(`${state.baseURL}/repro/s4-needs_user`)
    const tabs = page.getByRole('tablist', { name: '复现工作台内容', exact: true })
    const overview = tabs.getByRole('tab', { name: '概览', exact: true })
    const records = tabs.getByRole('tab', { name: '运行记录', exact: true })
    const resultsTab = tabs.getByRole('tab', { name: '结果与证据', exact: true })
    await overview.waitFor()
    await page.getByRole('radio', { name: '100 条样本', exact: true }).check()
    await overview.focus()
    await overview.press('ArrowRight')
    assert.equal(await records.getAttribute('aria-selected'), 'true')
    assert.ok(await records.evaluate(element => element === document.activeElement))
    assert.equal(await tabs.locator('[role="tab"][tabindex="0"]').count(), 1)
    const motion = await page.getByTestId('repro-workbench').evaluate(root => {
      const durationMs = value => Math.max(...value.split(',').map(part => parseFloat(part) * (part.trim().endsWith('ms') ? 1 : 1000)))
      const panel = root.querySelector('[role="tabpanel"]:not([hidden])')
      const indicator = root.querySelector('.repro-workbench-tab-indicator')
      const disclosure = root.querySelector('.repro-record-chevron')
      const panelStyle = getComputedStyle(panel)
      return { reduced: matchMedia('(prefers-reduced-motion: reduce)').matches, panelAnimation: panelStyle.animationName, animationMs: panelStyle.animationName === 'none' ? 0 : durationMs(panelStyle.animationDuration), indicatorMs: durationMs(getComputedStyle(indicator).transitionDuration), disclosureMs: disclosure ? durationMs(getComputedStyle(disclosure).transitionDuration) : null }
    })
    if (preference === 'reduce') assert.ok(motion.reduced && motion.animationMs <= 0.011 && motion.indicatorMs <= 0.011 && motion.disclosureMs !== null && motion.disclosureMs <= 0.011)
    else assert.ok(motion.animationMs > 0.011 && motion.indicatorMs > 0.011 && motion.disclosureMs > 0.011)
    await records.press('End')
    assert.equal(await resultsTab.getAttribute('aria-selected'), 'true')
    await resultsTab.press('Home')
    assert.equal(await overview.getAttribute('aria-selected'), 'true')
    assert.ok(await page.getByRole('radio', { name: '100 条样本', exact: true }).isChecked())
    results.push({ preference, motion, rovingKeyboard: true, retainedAnswer: true })
  }
  assert.equal(state.writes.length, 0)
  return { results, noImplicitSubmission: true }
}
