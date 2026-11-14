import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

async function settled(panel) {
  await panel.evaluate(async element => {
    await element.ownerDocument.fonts.ready
    await Promise.all(element.getAnimations({ subtree: true }).filter(animation => animation.effect?.getTiming().iterations !== Infinity).map(animation => animation.finished.catch(() => {})))
  })
}

async function targetGeometry(page, selector) {
  return page.locator(selector).evaluate(element => {
    const rect = element.getBoundingClientRect()
    const bar = document.querySelector('.repro-workbench-navigation').getBoundingClientRect()
    const main = document.querySelector('main').getBoundingClientRect()
    return { top: rect.top, bottom: rect.bottom, navigationBottom: bar.bottom, viewportBottom: Math.min(main.bottom, innerHeight), focused: element === document.activeElement, visible: rect.top >= bar.bottom - 2 && rect.top < Math.min(main.bottom, innerHeight) - 32 }
  })
}

export default async function workbenchJumps(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  const run = fixture.runs['s4-needs_user']
  run.plan.limitations = Array.from({ length: 50 }, (_, index) => `边界 ${index + 1}：只覆盖本次指定的数据与环境，其他条件仍需独立验证。`)
  await page.goto(`${state.baseURL}/repro/s4-needs_user`)
  const tabs = page.getByRole('tablist', { name: '复现工作台内容', exact: true })
  const overview = page.getByRole('tabpanel', { name: '概览', exact: true })
  await settled(overview)
  await page.locator('main').evaluate(element => { element.scrollTop = 1100 })
  const savedOverview = await page.locator('main').evaluate(element => element.scrollTop)
  assert.ok(savedOverview >= 900, 'Fixture must establish a genuinely deep overview position')
  await tabs.getByRole('tab', { name: '运行记录', exact: true }).click()
  await settled(page.getByRole('tabpanel', { name: '运行记录', exact: true }))
  await page.getByRole('button', { name: '查看当前操作', exact: true }).click()
  await settled(overview)
  const restoredAction = await targetGeometry(page, '#repro-pending-questions')
  await page.screenshot({ path: `${output}/s4-workbench-deep-jump.png`, scale: 'css', animations: 'disabled' })

  Object.assign(run, { session_id: 'fx-session' })
  state.controls.approvalItems = [{ ...structuredClone(state.data.approval), reason: Array.from({ length: 80 }, (_, index) => `完整授权说明 ${index + 1}：本次需要访问指定资源，仍需用户明确决定。`).join(' ') }]
  await page.goto(`${state.baseURL}/repro/s4-needs_user`)
  await page.getByTestId('repro-approval').waitFor()
  await settled(overview)
  await page.getByRole('link', { name: '确认运行规模', exact: true }).click()
  await settled(overview)
  const groupedQuestion = await targetGeometry(page, '#repro-pending-questions')
  await page.screenshot({ path: `${output}/s4-workbench-group-jump.png`, scale: 'css', animations: 'disabled' })
  state.diagnostics = { savedOverview, restoredAction, groupedQuestion }
  assert.equal(state.writes.length, 0)
  assert.ok(restoredAction.focused && restoredAction.visible, `Explicit current-action jump must reveal the safely focused region: ${JSON.stringify(state.diagnostics)}`)
  assert.ok(groupedQuestion.focused && groupedQuestion.visible, `Question shortcut must reveal the region below preceding long permission content: ${JSON.stringify(state.diagnostics)}`)
  return { ...state.diagnostics, noWrites: true }
}
