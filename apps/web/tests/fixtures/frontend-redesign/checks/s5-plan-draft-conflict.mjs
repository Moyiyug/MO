import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'

export default async function planDraftConflict(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installTaskFlows(page)
  await page.goto(`${state.baseURL}/tasks/s5-plan/plan`)
  await page.getByRole('button', { name: /^评分权重/ }).click()
  const weight = page.locator('#rubric-reproducibility')
  await weight.fill('0.55')
  await page.locator('summary').filter({ hasText: '计划步骤（共 6 步）' }).click()
  const enabled = page.getByRole('checkbox', { name: '启用步骤：理解实现路径', exact: true })
  await enabled.uncheck()
  fixture.controls.write = 409
  await page.getByRole('button', { name: '批准计划', exact: true }).click()
  await page.getByRole('dialog', { name: '确认批准计划？', exact: true }).getByRole('button', { name: '批准计划', exact: true }).click()
  await page.getByText('版本冲突', { exact: true }).waitFor()
  assert.equal(await weight.inputValue(), '0.55')
  assert.equal(state.writes.length, 1)

  fixture.plans['s5-plan'] = { ...structuredClone(fixture.plans['s5-plan']), id: 'plan-s5-plan-2', task_summary: '服务端新版计划的摘要。', report_rubric: { weights: Object.fromEntries(Object.keys(fixture.weights).map(key => [key, 0.2])) } }
  await page.getByRole('button', { name: '核对状态', exact: true }).click()
  const adopt = page.getByRole('button', { name: '载入新计划并替换草稿', exact: true })
  await adopt.waitFor()
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
  const observed = { weight: await weight.inputValue(), enabled: await enabled.isChecked(), writes: state.writes.length }
  state.diagnostics = { observed, expected: { weight: '0.55', enabled: false, writes: 1 } }
  await page.screenshot({ path: `${output}/s5-plan-draft-conflict-1440.png`, scale: 'css', animations: 'disabled' })
  assert.equal(observed.weight, '0.55', 'Reading a newer plan must retain the local weight until the user explicitly adopts it')
  assert.equal(observed.enabled, false, 'Reading a newer plan must retain the local step choice')
  assert.equal(state.writes.length, 1, 'Checking a conflict is read-only')
  await page.setViewportSize({ width: 390, height: 844 })
  await adopt.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/s5-plan-draft-conflict-390.png`, scale: 'css', animations: 'disabled' })
  await adopt.click()
  await page.getByText('服务端新版计划的摘要。', { exact: true }).waitFor()
  assert.equal(await weight.inputValue(), '0.2')
  assert.equal(await enabled.isChecked(), true, 'Only explicit adoption replaces local step choices')
  assert.equal(state.writes.length, 1, 'Adopting the read plan does not approve or execute it')
  return { observed, preservesDraftOnNewPlanRead: true, explicitAdoptionOnly: true, writes: 1 }
}
