import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function workbenchNavigation(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  const run = fixture.runs['s4-running']
  Object.assign(run, { stage: 'experiment', stage_zh: '正在检验样本', steps: structuredClone(state.data.run.steps), timeline: structuredClone(state.data.run.timeline) })
  await page.goto(`${state.baseURL}/repro/s4-running`)
  const tabs = page.getByRole('tablist', { name: '复现工作台内容', exact: true })
  await tabs.getByRole('tab', { name: '运行记录', exact: true }).click()
  await page.evaluate(() => document.fonts.ready)
  await page.getByRole('tabpanel', { name: '运行记录', exact: true }).evaluate(async element => {
    const finite = element.getAnimations({ subtree: true }).filter(animation => animation.effect?.getTiming().iterations !== Infinity)
    await Promise.all(finite.map(animation => animation.finished.catch(() => {})))
  })
  const logBefore = await page.getByTestId('repro-log').boundingBox()
  Object.assign(run, { status: 'needs_user', stage_zh: '等待用户', allowed_actions: ['answer', 'cancel'], pending_questions: structuredClone(fixture.runs['s4-needs_user'].pending_questions) })
  await page.getByTestId('repro-status').filter({ hasText: /等你|等待/ }).waitFor({ timeout: 15000 })
  assert.equal(await tabs.getByRole('tab', { name: '运行记录', exact: true }).getAttribute('aria-selected'), 'true', 'Polling must not steal the selected reading tab')
  const logAfter = await page.getByTestId('repro-log').boundingBox()
  state.diagnostics = { logBefore, logAfter }
  assert.ok(logBefore && logAfter && Math.abs(logAfter.y - logBefore.y) <= 2, `A new pending question must not insert a large card above active record reading: ${JSON.stringify(state.diagnostics)}`)
  await page.getByRole('button', { name: '查看当前操作', exact: true }).click()
  const current = page.locator('#repro-pending-questions')
  await current.waitFor()
  await page.waitForFunction(() => Boolean(document.activeElement?.closest('[data-testid="repro-current-action"]')))
  assert.doesNotMatch(await page.evaluate(() => document.activeElement?.textContent ?? ''), /^允许一次$/)
  assert.equal(await current.getByRole('radio', { checked: true }).count(), 0)
  await current.getByRole('radio', { name: '100 条样本', exact: true }).check()
  await tabs.getByRole('tab', { name: '运行记录', exact: true }).click()
  await tabs.getByRole('tab', { name: '概览', exact: true }).click()
  assert.ok(await current.getByRole('radio', { name: '100 条样本', exact: true }).isChecked(), 'Unsubmitted answer survives tab navigation')
  await page.screenshot({ path: `${output}/s4-workbench-poll-action.png`, scale: 'css', animations: 'disabled' })

  const historyHref = `${state.baseURL}/repro?view=history&q=${encodeURIComponent('同仓库')}&status=done`
  await page.goto(historyHref)
  const links = page.getByTestId('repro-run-link')
  await links.first().waitFor()
  await links.nth(6).scrollIntoViewIfNeeded()
  const oldScroll = await page.locator('main').evaluate(element => element.scrollTop)
  await links.nth(6).click()
  await page.getByTestId('repro-workbench').waitFor()
  await page.getByRole('link', { name: '返回历史', exact: true }).click()
  await links.first().waitFor()
  const params = new URL(page.url()).searchParams
  assert.equal(params.get('view'), 'history')
  assert.equal(params.get('q'), '同仓库')
  assert.equal(params.get('status'), 'done')
  const restoredScroll = await page.locator('main').evaluate(element => element.scrollTop)
  assert.ok(Math.abs(restoredScroll - oldScroll) <= 2, `Expected saved history position ${oldScroll}, saw ${restoredScroll}`)
  assert.equal(state.writes.length, 0, 'Selecting an answer without submit and reading history make no writes')
  return { pollPreservesTab: true, explicitJumpHasSafeFocus: true, answerDraftSurvivesTabs: true, historyQueryAndPositionRestored: true, oldScroll, restoredScroll, logBefore, logAfter, noWrites: true }
}
