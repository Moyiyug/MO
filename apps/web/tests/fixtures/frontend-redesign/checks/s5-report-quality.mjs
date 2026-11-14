import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'
import { settleReadingSurface } from '../touchGeometry.mjs'

export default async function reportQuality(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const fixture = await installResearchFlows(page)
  const surfaces = []
  const labels = { supported: '结论有充分支持', conditional: '结论需附条件理解', insufficient: '证据不足，暂不能形成最终结论' }
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 900 })
    for (const quality of ['supported', 'conditional', 'insufficient', 'fallback']) {
      fixture.controls.quality = quality
      await page.goto(`${state.baseURL}/tasks/s5-report/report?version=2`)
      const article = page.getByRole('article', { name: '研究报告正文', exact: true })
      await article.waitFor()
      if (labels[quality]) await page.getByText(labels[quality], { exact: true }).waitFor()
      const confirm = page.getByRole('button', { name: '确认报告版本 2', exact: true })
      assert.equal(await confirm.isDisabled(), quality !== 'supported', `Confirmation gate ${quality}`)
      await settleReadingSurface(page)
      const paragraph = article.locator('#report-section-problem_framing .mo-report-article-markdown p').first()
      const reading = await paragraph.evaluate(element => ({ width: element.getBoundingClientRect().width, font: getComputedStyle(element).fontSize, line: getComputedStyle(element).lineHeight, page: document.documentElement.scrollWidth, viewport: innerWidth }))
      assert.equal(reading.font, '16px')
      assert.equal(reading.line, '28px')
      assert.ok(reading.width <= 760 && reading.page <= reading.viewport + 1, `Reading geometry ${JSON.stringify(reading)}`)
      assert.equal(await article.locator('[id^="report-section-"]').count(), 8)
      await page.screenshot({ path: `${output}/s5-report-${quality}-${width}.png`, scale: 'css', animations: 'disabled' })
      surfaces.push({ width, quality, reading })
    }
    fixture.controls.quality = 'insufficient'
    fixture.controls.boundedConfirm = true
    await page.goto(`${state.baseURL}/tasks/s5-report/report?version=2`)
    await page.getByRole('article', { name: '研究报告正文', exact: true }).waitFor()
    await page.getByText(labels.insufficient, { exact: true }).waitFor()
    assert.equal(await page.getByRole('button', { name: '确认报告版本 2', exact: true }).isEnabled(), true, 'An honestly bounded report can be confirmed when its actual snapshot-bound gate passes')
    assert.equal(await page.getByText('补证后再确认', { exact: true }).count(), 0, 'Evidence boundary is not itself a failed confirmation gate')
    await settleReadingSurface(page)
    await page.screenshot({ path: `${output}/s5-report-bounded-confirmable-${width}.png`, scale: 'css', animations: 'disabled' })
    surfaces.push({ width, quality: 'insufficient', gatePassed: true, confirmable: true })
    fixture.controls.boundedConfirm = false
  }
  assert.equal(state.writes.length, 0, 'Reading quality variants cannot generate or confirm reports')
  return { surfaces, fourQualityStates: true, boundedGatePassingConfirmable: true, compatibilityCannotConfirm: true, readingWidth: true, writes: 0 }
}
