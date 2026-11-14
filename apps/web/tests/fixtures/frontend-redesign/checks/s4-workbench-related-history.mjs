import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function relatedHistory(page) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  for (const run of Object.values(fixture.runs).filter(run => run.id.startsWith('s4-history-'))) {
    run.plan.previous_run_id = 's4-awaiting_approval'
    run.recovery_candidate_id = 's4-approved'
    run.revision_candidate_id = 's4-blocked'
  }
  const expected = { view: 'history', q: '同仓库', status: 'done', cursor: 's4-history-35' }
  await page.goto(`${state.baseURL}/repro?${new URLSearchParams(expected)}`)
  const results = []
  for (const [name, destination] of [['查看上一尝试', 's4-awaiting_approval'], ['查看恢复尝试', 's4-approved'], ['查看设计修订尝试', 's4-blocked']]) {
    const links = page.getByTestId('repro-run-link')
    await links.nth(6).waitFor()
    await links.nth(6).scrollIntoViewIfNeeded()
    const oldScroll = await page.locator('main').evaluate(element => element.scrollTop)
    await links.nth(6).click()
    await page.getByRole('tab', { name: '概览', exact: true }).click()
    await page.getByTestId('repro-plan').locator('summary').first().click()
    await page.getByRole('link', { name, exact: true }).click()
    await page.waitForURL(`**/repro/${destination}`)
    await page.getByRole('link', { name: '返回历史', exact: true }).click()
    await links.first().waitFor()
    const params = new URL(page.url()).searchParams
    for (const [key, value] of Object.entries(expected)) assert.equal(params.get(key), value, `${name} must preserve ${key}`)
    const restoredScroll = await page.locator('main').evaluate(element => element.scrollTop)
    assert.ok(Math.abs(restoredScroll - oldScroll) <= 2, `${name}: expected saved history position ${oldScroll}, saw ${restoredScroll}`)
    results.push({ name, destination, oldScroll, restoredScroll })
  }
  assert.equal(state.writes.length, 0)
  return { results, noWrites: true }
}
