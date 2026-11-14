import assert from 'node:assert/strict'
import { installSettingsFlows } from '../settingsFlows.mjs'

export default async function settingsMemory(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installSettingsFlows(page)
  await page.goto(`${state.baseURL}/settings/memory`)
  const list = page.getByRole('list', { name: '记忆列表', exact: true })
  await list.locator('li').first().waitFor()
  const count = await list.locator(':scope > li').count()
  assert.ok(count > 0 && count < 36, 'Memory collection is bounded by pagination')
  const firstPage = await list.locator(':scope > li').first().innerText()
  await page.getByRole('button', { name: '下一页', exact: true }).click()
  assert.notEqual(await list.locator(':scope > li').first().innerText(), firstPage)
  const search = page.getByRole('searchbox', { name: '搜索记忆', exact: true })
  await search.fill('36：')
  await list.getByText(fixture.memories[35].content, { exact: true }).waitFor()
  assert.equal(await list.locator(':scope > li').count(), 1)
  await page.getByRole('tablist', { name: '记忆范围', exact: true }).getByRole('tab', { name: '关于我', exact: true }).click()
  await page.getByText('没有匹配的记忆。', { exact: true }).waitFor()
  await page.getByRole('tablist', { name: '记忆范围', exact: true }).getByRole('tab', { name: '全部', exact: true }).click()
  await list.locator('li').first().waitFor()
  assert.equal(state.writes.length, 0)
  await list.getByRole('button', { name: '删除', exact: true }).click()
  await page.getByRole('button', { name: '撤销', exact: true }).click()
  await list.getByText(fixture.memories[35].content, { exact: true }).waitFor()
  assert.equal(fixture.memories[35].status, 'active')
  assert.equal(state.writes.length, 2)
  fixture.controls.write = 503
  await list.getByRole('button', { name: '删除', exact: true }).click()
  await page.getByText(/删除失败|操作失败|无法确认/).first().waitFor()
  assert.equal(await list.getByText(fixture.memories[35].content, { exact: true }).isVisible(), true)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-settings-memory-failure-390.png`, scale: 'css', animations: 'disabled' })
  assert.equal(state.writes.length, 3)
  return { pageAndScopeFilters: true, deleteUndo: true, errorKeepsRecord: true, writes: 3 }
}
