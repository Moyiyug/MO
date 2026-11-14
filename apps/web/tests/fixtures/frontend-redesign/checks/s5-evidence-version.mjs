import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'

// AC-TASK-05: historical evidence must remain bound to its report version.
export default async function evidenceVersion(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const fixture = await installResearchFlows(page)
  const query = new URLSearchParams({ reportVersion: '1', section: 'conclusion', evidence: 's5-evidence-old' })
  await page.goto(`${state.baseURL}/tasks/s5-report/evidence?${query}`)
  const target = page.getByRole('button', { name: '查看证据 E01：第 1 版固定证据', exact: true })
  await target.waitFor()
  assert.doesNotMatch(await page.locator('body').innerText(), /最新集合专属文字/)
  await page.getByRole('searchbox', { name: '搜索证据', exact: true }).fill('不会匹配任何普通记录')
  await page.getByText('链接目标不符合当前筛选，已单独保留便于定位。', { exact: true }).waitFor()
  assert.equal(await target.isVisible(), true, 'Deep-linked evidence stays reachable when a filter excludes it')
  const returnLink = page.getByRole('link', { name: '在报告中查看', exact: true })
  const href = await returnLink.getAttribute('href')
  assert.match(href, /\/tasks\/s5-report\/report\/conclusion\?/)
  assert.equal(new URL(href, state.baseURL).searchParams.get('version'), '1')
  assert.equal(new URL(href, state.baseURL).searchParams.get('evidence'), 's5-evidence-old')
  await page.screenshot({ path: `${output}/s5-evidence-historical-1440.png`, scale: 'css', animations: 'disabled' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('radio', { name: '证据索引', exact: true }).check()
  assert.equal(await target.isVisible(), true, 'Pinned target remains reachable in the narrow index')
  assert.equal(await page.getByRole('searchbox', { name: '搜索证据', exact: true }).inputValue(), '不会匹配任何普通记录')
  await page.screenshot({ path: `${output}/s5-evidence-filtered-390.png`, scale: 'css', animations: 'disabled' })
  await page.getByRole('radio', { name: '证据详情', exact: true }).check()
  await returnLink.waitFor()
  await page.screenshot({ path: `${output}/s5-evidence-detail-390.png`, scale: 'css', animations: 'disabled' })
  await returnLink.click()
  await page.waitForURL('**/tasks/s5-report/report/conclusion?*')
  await page.getByRole('heading', { name: '结论与范围', exact: true }).first().waitFor()
  assert.equal(new URL(page.url()).searchParams.get('version'), '1')
  assert.ok(fixture.reads.includes('report/versions/1/evidence-index'))
  await page.goto(`${state.baseURL}/tasks/s5-report/evidence?reportVersion=1&section=conclusion&evidence=s5-evidence-missing`)
  await page.getByText('链接的证据不存在', { exact: true }).waitFor()
  assert.equal(new URL(await returnLink.getAttribute('href'), state.baseURL).searchParams.get('evidence'), 's5-evidence-missing')
  await page.getByRole('radio', { name: '证据索引', exact: true }).check()
  await page.getByText('链接指向的证据当前不存在，其他证据仍可浏览。', { exact: true }).waitFor()
  await page.getByRole('button', { name: '清除链接目标', exact: true }).click()
  await page.waitForFunction(() => !new URL(location.href).searchParams.has('evidence'))
  await target.waitFor()
  assert.doesNotMatch(await page.locator('body').innerText(), /最新集合专属文字/)
  assert.equal(state.writes.length, 0)
  return { historicalVersion: 1, filteredTargetReachable: true, missingTargetExplicit: true, returnHref: href, reads: fixture.reads, writes: 0 }
}
