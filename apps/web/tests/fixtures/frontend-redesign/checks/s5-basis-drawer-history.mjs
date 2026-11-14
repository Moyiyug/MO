import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'

export default async function basisDrawerHistory(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  await installResearchFlows(page)
  await page.goto(`${state.baseURL}/tasks/s5-report/basis?tab=evidence&artifact=research_landscape`)
  const navigation = page.getByRole('navigation', { name: '依据分类', exact: true })
  await navigation.getByRole('link', { name: /科研产物/ }).click()
  await page.getByRole('button', { name: '查看仓库 离线示例实现', exact: true }).click()
  const drawer = page.getByRole('dialog', { name: '仓库详情', exact: true })
  await drawer.waitFor()
  await page.getByText('未找到仓库分析', { exact: true }).waitFor()
  await page.goBack()
  await page.waitForFunction(() => new URL(location.href).searchParams.get('tab') === 'evidence')
  await drawer.waitFor({ state: 'hidden' })
  assert.notEqual(await page.evaluate(() => document.body.style.overflow), 'hidden', 'Inactive retained panel releases its portal scroll lock')
  const search = page.getByRole('searchbox', { name: '搜索证据', exact: true })
  await search.fill('证据页面可继续操作')
  assert.equal(await search.inputValue(), '证据页面可继续操作')
  assert.ok(await search.evaluate(element => element === document.activeElement), 'Inactive drawer cannot trap the destination focus')
  await page.screenshot({ path: `${output}/s5-basis-drawer-return-1440.png`, scale: 'css', animations: 'disabled' })
  assert.equal(state.writes.length, 0)
  return { realHistoryBack: true, inactivePortalHidden: true, destinationFocusAndScrollReleased: true, writes: 0 }
}
