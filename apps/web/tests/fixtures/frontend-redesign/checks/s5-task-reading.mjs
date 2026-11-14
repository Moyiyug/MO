import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function taskReading(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installTaskFlows(page)
  await page.goto(`${state.baseURL}/tasks`)
  const list = page.getByRole('list', { name: '研究任务', exact: true })
  await list.waitFor()
  const first = list.locator('.m3-task-row').first()
  assert.ok(Array.from(await first.getByRole('heading').innerText()).length <= 40, 'Task title is actually short, not only visually clipped')
  await first.locator('summary').filter({ hasText: '完整研究目标' }).click()
  await first.getByText(fixture.tasks['s5-plan'].goal, { exact: true }).waitFor()
  await first.locator('summary').filter({ hasText: '完整研究目标' }).click()
  await page.screenshot({ path: `${output}/s5-tasks-1440.png`, scale: 'css', animations: 'disabled' })
  await page.setViewportSize({ width: 390, height: 844 })
  const titleGeometry = await first.getByRole('heading').evaluate(element => ({ height: element.getBoundingClientRect().height, lineHeight: Number.parseFloat(getComputedStyle(element).lineHeight) }))
  assert.ok(titleGeometry.height <= titleGeometry.lineHeight * 3 + 1, `Narrow task title remains scannable: ${JSON.stringify(titleGeometry)}`)
  await page.screenshot({ path: `${output}/s5-tasks-390.png`, scale: 'css', animations: 'disabled' })
  const attention = page.getByRole('group', { name: '筛选状态', exact: true }).getByRole('button', { name: /需要处理|等你确认/ })
  await attention.click()
  assert.equal(await list.locator('.m3-task-row').count(), 3)
  await page.getByRole('searchbox', { name: '搜索任务', exact: true }).fill('没有匹配的研究目标')
  await page.getByText('没有符合当前筛选条件的任务。', { exact: true }).waitFor()

  await page.goto(`${state.baseURL}/tasks/s5-plan/plan`)
  const title = page.locator('.m3-task-head h1')
  await title.waitFor()
  assert.ok(Array.from(await title.innerText()).length <= 40)
  await page.locator('.m3-task-head summary').filter({ hasText: '完整研究目标' }).click()
  const goalOccurrences = await page.locator('body').evaluate((element, goal) => element.innerText.split(goal).length - 1, fixture.tasks['s5-plan'].goal)
  assert.equal(goalOccurrences, 1, 'Full research goal has one visible authoritative location')
  await page.screenshot({ path: `${output}/s5-plan-goal-390.png`, scale: 'css', animations: 'disabled' })

  await page.goto(`${state.baseURL}/tasks/new`)
  await page.getByRole('textbox', { name: '研究目标', exact: true }).fill('输入尚未提交，切换高级设置和尺寸后应保留。')
  await page.getByRole('button', { name: '高级设置', exact: true }).click()
  await page.screenshot({ path: `${output}/s5-create-advanced-390.png`, scale: 'css', animations: 'disabled' })
  await page.getByRole('button', { name: '高级设置', exact: true }).click()
  await page.setViewportSize({ width: 1440, height: 900 })
  assert.equal(await page.getByRole('textbox', { name: '研究目标', exact: true }).inputValue(), '输入尚未提交，切换高级设置和尺寸后应保留。')
  await page.screenshot({ path: `${output}/s5-create-1440.png`, scale: 'css', animations: 'disabled' })
  assert.equal(state.writes.length, 0)
  return { shortActualTitles: true, titleGeometry, fullGoalSingleEntry: true, filters: true, advancedSettingsRetainDraft: true, writes: 0 }
}
