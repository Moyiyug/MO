import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function createFeedback(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installTaskFlows(page)
  fixture.controls.write = 422
  await page.goto(`${state.baseURL}/tasks/new`)
  const goal = page.getByRole('textbox', { name: '研究目标', exact: true })
  const create = page.getByRole('button', { name: '创建并开始规划', exact: true })
  const first = '固定样本中比较检索流程，并保留未验证范围。'
  await goal.fill(first)
  await create.click()
  await page.getByText('任务未创建。请检查目标、来源和高级设置后重试。', { exact: true }).waitFor()
  assert.equal(await goal.inputValue(), first)
  assert.equal(await create.isEnabled(), true)
  assert.equal(state.writes.length, 1)
  assert.equal(state.writes[0].path, '/api/tasks')

  const corrected = `${first}本次只核对来源与代码声明。`
  await goal.fill(corrected)
  fixture.controls.write = 'lost'
  await create.click()
  await page.getByText('结果待核对', { exact: true }).waitFor()
  assert.equal(state.writes.length, 2)
  assert.equal(state.writes[1].body.goal, corrected)
  assert.equal(await goal.inputValue(), corrected)
  assert.equal(await create.isDisabled(), true)
  const check = page.getByRole('link', { name: /任务列表.*核对|前往任务列表|查看任务列表/ })
  await check.waitFor()
  assert.equal(await check.getAttribute('target'), '_blank', 'Checking the list keeps the current unsaved draft mounted')
  assert.equal(await check.getAttribute('href'), '/tasks')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: '高级设置', exact: true }).click()
  await page.getByRole('button', { name: '高级设置', exact: true }).click()
  await page.setViewportSize({ width: 1440, height: 900 })
  assert.equal(await goal.inputValue(), corrected)
  assert.equal(await create.isDisabled(), true)
  assert.equal(state.writes.length, 2, 'Resizing and reading cannot automatically recreate the task')
  await page.screenshot({ path: `${output}/s5-task-create-unknown-1440.png`, scale: 'css', animations: 'disabled' })
  return { definiteFailureCorrectable: true, unknownCannotAutoRetry: true, draftRetainedInMountedView: true, checkingPreservesCurrentView: true, writes: 2 }
}
