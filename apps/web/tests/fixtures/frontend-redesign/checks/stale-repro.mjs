import assert from 'node:assert/strict'

export default async function staleRepro(page, { output }) {
  const state = page.__frontendAcceptance
  const results = []
  for (const pending of [false, true]) {
    let reads = 0
    const matcher = '**/repro/runs/fx-run'
    await page.route(matcher, async route => {
      if (route.request().method() !== 'GET') throw Error('Unexpected mutation')
      reads += 1
      const run = { ...state.data.run, status: 'running', stage_zh: '离线运行样本', pending_questions: pending ? [{ id: 'q-offline', kind: 'text', topic: '范围', question: '请补充样本范围', options: [], round: 1, answer: null }] : [] }
      await route.fulfill({ status: reads === 1 ? 200 : 503, contentType: 'application/json', body: JSON.stringify(reads === 1 ? run : { detail: '离线读取失败' }) })
    })
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto(`${state.baseURL}/repro/fx-run`)
    const tabs = page.getByRole('tablist', { name: '复现工作台内容', exact: true })
    await tabs.getByRole('tab', { name: '运行记录', exact: true }).click()
    const feedback = page.locator('[data-feedback="stale"]')
    await feedback.waitFor({ timeout: 15000 })
    assert.equal(await tabs.getByRole('tab', { name: '运行记录', exact: true }).getAttribute('aria-selected'), 'true')
    const panel = page.getByRole('tabpanel', { name: '运行记录', exact: true })
    assert.ok(await panel.getByTestId('repro-log').isVisible(), 'Cached records stay available during read failure')
    const geometry = {
      workbench: await page.getByTestId('repro-workbench').boundingBox(),
      feedback: await feedback.boundingBox(),
      panel: await panel.boundingBox(),
      overflow: await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      clippedFeedback: await feedback.evaluate(element => element.scrollHeight > element.clientHeight + 1),
    }
    assert.ok(geometry.panel && geometry.panel.height >= 150, 'Cached reading region remains usable')
    assert.ok(geometry.feedback && geometry.feedback.height > 0 && !geometry.clippedFeedback, 'Stale feedback is readable')
    assert.ok(geometry.overflow <= 1, 'Cached failure has no page-wide horizontal overflow')
    await page.screenshot({ path: `${output}/stale-repro-${pending ? 'pending' : 'plain'}.png`, animations: 'disabled', scale: 'css' })
    if (pending) {
      await tabs.getByRole('tab', { name: '概览', exact: true }).click()
      await page.getByRole('textbox', { name: '请补充样本范围', exact: true }).waitFor()
    }
    results.push({ pending, reads, ...geometry })
    await page.unroute(matcher)
  }
  assert.equal(state.writes.length, 0)
  return { results, cachedRecordsReadable: true, selectedTabRetained: true, noWrites: true }
}
