import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'

// Prepared against the approved interaction contract. Labels are reconciled
// with the actual T14 implementation before this case is accepted.
export default async function comparisonReading(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const fixture = await installResearchFlows(page)
  const matrix = fixture.comparison
  for (let index = 2; index < 8; index += 1) {
    const repo = `https://github.com/fixture/search-${String.fromCharCode(97 + index)}`
    const score = 0.5 + index * 0.05
    matrix.repo_urls.push(repo)
    matrix.rankings.push({ repo_url: repo, repo_name: `方案 ${String.fromCharCode(65 + index)}`, weighted_total: score, per_dimension: Object.fromEntries(matrix.dimensions.map(key => [key, score])) })
    matrix.scores.push(...matrix.dimensions.map(dimension => ({ dimension, repo_url: repo, score, rationale: `方案 ${String.fromCharCode(65 + index)} 在 ${dimension} 的离线证据说明，仍限于固定样本。`, evidence_ids: ['s5-evidence-current'], label: 'inference' })))
  }
  matrix.rankings.sort((a, b) => b.weighted_total - a.weighted_total)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/tasks/s5-report/comparison`)
  const scenario = page.getByRole('heading', { name: '场景与取舍', exact: true })
  await scenario.waitFor()
  const order = await page.getByRole('heading', { name: '加权排名', exact: true }).evaluate((rank, scenarioText) => {
    const scope = [...document.querySelectorAll('h2')].find(element => element.textContent === scenarioText)
    return Boolean(scope && (scope.compareDocumentPosition(rank) & Node.DOCUMENT_POSITION_FOLLOWING))
  }, '场景与取舍')
  assert.equal(order, true, 'Scenarios and tradeoffs precede the score ranking')

  const scheme = page.getByRole('combobox', { name: '阅读方案', exact: true })
  await scheme.selectOption(matrix.repo_urls.at(-1))
  await page.getByText('方案 H 在 reproducibility 的离线证据说明，仍限于固定样本。', { exact: true }).first().waitFor()
  await page.getByRole('radio', { name: '按维度', exact: true }).check()
  await page.getByRole('combobox', { name: '阅读维度', exact: true }).selectOption('extensibility')
  await page.getByText('方案 H 在 extensibility 的离线证据说明，仍限于固定样本。', { exact: true }).first().waitFor()
  await page.screenshot({ path: `${output}/s5-comparison-dimension-390.png`, scale: 'css', animations: 'disabled' })

  await page.locator('summary').filter({ hasText: /^查看完整比较表$/ }).click()
  const table = page.getByRole('table', { name: '维度对比', exact: true })
  await table.waitFor()
  assert.equal(await table.locator('tbody tr').count(), matrix.dimensions.length)
  assert.equal(await table.locator('tbody tr').first().locator('td').count(), 8)
  const geometry = await table.evaluate(element => {
    const region = element.closest('[role="region"]')
    return { table: element.getBoundingClientRect().width, region: region.getBoundingClientRect().width, scroll: region.scrollWidth, page: document.documentElement.scrollWidth, viewport: innerWidth }
  })
  assert.ok(geometry.table > geometry.region && geometry.scroll > geometry.region, 'Full comparison data remains in its own scroll region')
  assert.ok(geometry.page <= geometry.viewport + 1, 'Wide comparison table cannot widen the ordinary page')
  await table.locator('tbody tr').last().locator('td').last().scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/s5-comparison-full-table-390.png`, scale: 'css', animations: 'disabled' })
  assert.equal(state.writes.length, 0)
  return { repositories: 8, dimensions: matrix.dimensions.length, scenariosFirst: true, perOptionAndDimensionReadable: true, fullTableReachable: true, geometry, writes: 0 }
}
