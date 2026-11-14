import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

// Run after T10 freezes. Semantic tab names come from the approved workbench plan.
export default async function workbenchStates(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  const rows = []
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: width < 600 ? 844 : 900 })
    for (const status of ['preparing', 'pending', 'awaiting_approval', 'approved', 'running', 'needs_user', 'blocked', 'failed', 'done', 'interrupted', 'stale', 'readonly']) {
      await page.goto(`${state.baseURL}/repro/s4-${status}`)
      const tabs = page.getByRole('tablist', { name: '复现工作台内容', exact: true })
      await tabs.waitFor()
      const selected = tabs.getByRole('tab', { selected: true })
      assert.equal(await selected.count(), 1)
      const activeName = await selected.innerText()
      assert.match(activeName, ['done', 'readonly'].includes(status) ? /结果与证据/ : /概览/)
      const geometry = await page.evaluate(() => ({ scroll: document.documentElement.scrollWidth, width: innerWidth }))
      assert.ok(geometry.scroll <= geometry.width + 1, `${status} overflows at ${width}`)
      for (const tab of ['概览', '运行记录', '结果与证据']) {
        await tabs.getByRole('tab', { name: tab, exact: true }).click()
        assert.equal(await tabs.getByRole('tab', { name: tab, exact: true }).getAttribute('aria-selected'), 'true')
      }
      assert.equal(state.writes.length, 0, 'Reading states and switching tabs cannot approve, execute or recover')
      rows.push({ width, status, initialTab: activeName, readableTabs: 3, geometry })
      if (['awaiting_approval', 'needs_user', 'running', 'done'].includes(status)) {
        await tabs.getByRole('tab', { name: ['done', 'readonly'].includes(status) ? '结果与证据' : '概览', exact: true }).click()
        await page.screenshot({ path: `${output}/s4-workbench-${status}-${width}.png`, scale: 'css', animations: 'disabled' })
      }
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`${state.baseURL}/repro/s4-awaiting_approval`)
  await page.getByRole('button', { name: '批准此计划', exact: true }).click()
  await page.getByRole('button', { name: '开始执行', exact: true }).waitFor()
  assert.equal(state.writes.filter(item => item.path.endsWith('/plan/approve')).length, 1)
  assert.equal(state.writes.filter(item => item.path.endsWith('/execute')).length, 0)
  assert.equal(fixture.runs['s4-awaiting_approval'].status, 'approved')
  await page.getByRole('button', { name: '开始执行', exact: true }).click()
  await page.getByTestId('repro-status').filter({ hasText: '运行中' }).waitFor()
  assert.equal(state.writes.filter(item => item.path.endsWith('/execute')).length, 1)
  return { rows, states: 12, surfaces: rows.length, approvalSeparateFromExecution: true }
}
