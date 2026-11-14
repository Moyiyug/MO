import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'

export default async function comparisonWeights(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const fixture = await installResearchFlows(page)
  await page.goto(`${state.baseURL}/tasks/s5-report/comparison`)
  await page.getByRole('heading', { name: '场景与取舍', exact: true }).waitFor()
  const weightPanel = page.locator('summary').filter({ hasText: /^权重编辑$/ })
  if (await weightPanel.count()) await weightPanel.click()
  const weight = page.getByRole('spinbutton', { name: '权重 reproducibility', exact: true })
  await weight.waitFor()
  const submit = page.getByRole('button', { name: '应用权重', exact: true })
  for (const invalid of ['-0.2', '0', '0.9']) {
    await weight.fill(invalid)
    assert.equal(await submit.isDisabled(), true, `Illegal weight combination ${invalid} cannot submit`)
  }
  assert.equal(state.writes.length, 0)
  await weight.fill('0.3')
  await page.getByRole('spinbutton', { name: '权重 documentation', exact: true }).fill('0.1')
  assert.equal(await submit.isEnabled(), true)
  await submit.click()
  await page.getByText('权重已重算，排名以服务端结果为准。', { exact: true }).waitFor()
  assert.equal(state.writes.length, 1)
  assert.equal(state.writes[0].path, '/api/tasks/s5-report/comparison')
  assert.deepEqual(state.writes[0].body.weights, { ...fixture.comparison.weights, reproducibility: 0.3, documentation: 0.1 })
  await page.screenshot({ path: `${output}/s5-comparison-1440.png`, scale: 'css', animations: 'disabled' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-comparison-390.png`, scale: 'css', animations: 'disabled' })
  fixture.controls.comparisonWrite = 503
  const previous = structuredClone(fixture.comparison.weights)
  if (!(await weight.isVisible())) await weightPanel.click()
  await weight.fill('0.35')
  await page.getByRole('spinbutton', { name: '权重 documentation', exact: true }).fill('0.05')
  await submit.click()
  await page.locator('main').getByText(/结果待核对|重算失败|无法确认|提交失败/).first().waitFor()
  assert.equal(await weight.inputValue(), '0.35', 'Failed recompute preserves local weight')
  assert.deepEqual(fixture.comparison.weights, previous)
  assert.equal(state.writes.length, 2, 'Failure cannot automatically submit again')
  return { invalidWeightsBlocked: true, explicitRecompute: true, failureRetainsDraft: true, writes: 2 }
}
