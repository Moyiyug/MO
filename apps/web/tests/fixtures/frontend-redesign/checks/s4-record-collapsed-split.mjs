import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { addReproRecords } from '../reproRecords.mjs'

export default async function collapsedSplit(page) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  const records = addReproRecords(fixture)
  const run = fixture.runs['s4-running']
  run.steps = structuredClone(records.steps.slice(0, 2))
  await page.goto(`${state.baseURL}/repro/s4-running`)
  await page.getByRole('tab', { name: '运行记录', exact: true }).click()
  await page.getByRole('region', { name: '执行步骤', exact: true }).locator('summary').filter({ hasText: /^执行步骤/ }).click()
  const repeat = page.getByTestId('repro-step-repeat').locator('xpath=ancestor::button')
  await repeat.click()
  await repeat.click()
  assert.equal(await repeat.getAttribute('aria-expanded'), 'false')
  Object.assign(run.steps[1], { status: 'failed', verified: false, exit_code: 1, tail: '离线状态已变更' })
  await page.waitForFunction(() => document.getElementById('repro-step-duplicate-late')?.dataset.status === 'failed')
  const cards = []
  for (const id of ['duplicate-early', 'duplicate-late']) cards.push({ id, visible: await page.locator(`#repro-step-${id}`).isVisible() })
  state.diagnostics = cards
  assert.ok(cards.every(card => card.visible), `Splitting a collapsed group must leave each standalone step reachable: ${JSON.stringify(cards)}`)
  assert.equal(state.writes.length, 0)
  return { cards, noWrites: true }
}
