import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function revisionVersion(page) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  fixture.controls.revisionWrite = 409
  await page.goto(`${state.baseURL}/repro/s4-blocked`)
  await page.getByRole('button', { name: '修订实验条件', exact: true }).click()
  const form = page.getByRole('form', { name: '修订实验设计' })
  await form.getByRole('textbox', { name: '实验目标', exact: true }).fill('本地修正目标，冲突后仍须保留')
  await form.getByLabel('计划底库规模（逗号分隔）').fill('500')
  await form.getByRole('button', { name: '生成修订计划', exact: true }).click()
  await form.getByRole('button', { name: '核对修订结果', exact: true }).click()
  await form.getByRole('button', { name: '重试原请求', exact: true }).waitFor()
  fixture.runs['s4-blocked'].plan.version = 2
  fixture.runs['s4-blocked'].plan.hash = 'server-version-two'
  fixture.runs['s4-blocked'].plan.experiment_design.objective = '服务端当前目标'
  await form.getByRole('button', { name: '载入当前计划（保留草稿）', exact: true }).click()
  await form.getByText('服务端已有新版计划，本地修改已保留。请比较条件后在当前计划中重新修订。', { exact: true }).waitFor()
  await form.locator('summary').filter({ hasText: '比较当前服务端条件' }).click()
  await form.getByText('服务端当前目标', { exact: true }).waitFor()
  assert.equal(await form.getByRole('textbox', { name: '实验目标', exact: true }).inputValue(), '本地修正目标，冲突后仍须保留')
  assert.equal(await form.getByRole('button', { name: '重试原请求', exact: true }).isEnabled(), false)
  await form.getByRole('button', { name: '使用当前版本修订保留的草稿', exact: true }).click()
  fixture.controls.revisionWrite = 200
  await form.getByRole('button', { name: '生成修订计划', exact: true }).click()
  await form.getByRole('link', { name: '打开新尝试并审阅计划', exact: true }).waitFor()
  const writes = state.writes.filter(item => item.path.endsWith('/plan/revise-design'))
  assert.equal(writes.length, 2)
  assert.equal(writes[0].body.plan_version, 1)
  assert.equal(writes[1].body.plan_version, 2)
  assert.equal(writes[1].body.plan_hash, 'server-version-two')
  assert.notEqual(writes[0].body.request_id, writes[1].body.request_id)
  assert.equal(writes[1].body.experiment_design.objective, '本地修正目标，冲突后仍须保留')
  return { explicitVersionAdoption: true, preservedDraft: true, requests: writes.length }
}
