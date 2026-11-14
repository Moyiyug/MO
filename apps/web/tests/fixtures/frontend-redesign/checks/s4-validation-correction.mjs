import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function validationCorrection(page) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  fixture.controls.revisionWrite = 422
  await page.goto(`${state.baseURL}/repro/s4-blocked`)
  await page.getByRole('button', { name: '修订实验条件', exact: true }).click()
  const form = page.getByRole('form', { name: '修订实验设计' })
  await form.getByRole('textbox', { name: '候选库范围', exact: true }).fill('需要修正的候选范围')
  await form.getByRole('button', { name: '生成修订计划', exact: true }).click()
  await form.getByRole('alert').waitFor()
  assert.equal(await form.getByRole('textbox', { name: '候选库范围', exact: true }).inputValue(), '需要修正的候选范围')
  await form.getByRole('textbox', { name: '候选库范围', exact: true }).fill('已修正为固定的 500 条样本')
  fixture.controls.revisionWrite = 200
  await form.getByRole('button', { name: '生成修订计划', exact: true }).click()
  await form.getByRole('link', { name: '打开新尝试并审阅计划', exact: true }).waitFor()
  const revisions = state.writes.filter(item => item.path.endsWith('/plan/revise-design'))
  assert.equal(revisions.length, 2)
  assert.notEqual(revisions[0].body.request_id, revisions[1].body.request_id)
  assert.equal(revisions[1].body.experiment_design.candidate_scope, '已修正为固定的 500 条样本')

  fixture.controls.continueWrite = 422
  await page.goto(`${state.baseURL}/repro/s4-done`)
  const field = page.getByRole('textbox', { name: '继续指示', exact: true })
  await field.fill('待修正的继续说明')
  await page.getByRole('button', { name: '继续', exact: true }).click()
  await page.getByRole('alert').waitFor()
  assert.equal(await field.inputValue(), '待修正的继续说明')
  await field.fill('修正后的继续说明，仅核对已有证据')
  fixture.controls.continueWrite = 200
  await page.getByRole('button', { name: '继续', exact: true }).click()
  await page.waitForFunction(() => !document.querySelector('.repro-action-feedback'))
  const continuations = state.writes.filter(item => item.path.endsWith('/continue'))
  assert.equal(continuations.length, 2)
  assert.notEqual(continuations[0].body.client_request_id, continuations[1].body.client_request_id)
  assert.equal(continuations[1].body.text, '修正后的继续说明，仅核对已有证据')
  assert.equal(fixture.controls.acceptedContinue, 1)
  return { designCorrection: true, continuationCorrection: true, revisions: 2, continuations: 2 }
}
