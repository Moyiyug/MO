import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function designRevision(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  const results = []
  for (const failure of [503, 409, 'notReceived', 'lost']) {
    fixture.controls.revisionWrite = failure
    const before = state.writes.length
    await page.goto(`${state.baseURL}/repro/s4-blocked`)
    await page.getByRole('button', { name: '修订实验条件', exact: true }).click()
    const form = page.getByRole('form', { name: '修订实验设计' })
    await form.getByLabel('计划底库规模（逗号分隔）').fill('500')
    await form.getByLabel('留出样本数', { exact: true }).fill('100')
    await form.getByRole('button', { name: '生成修订计划', exact: true }).click()
    await form.getByRole('button', { name: '核对修订结果', exact: true }).waitFor()
    const sent = state.writes.slice(before).filter(item => item.path.endsWith('/plan/revise-design'))
    assert.equal(sent.length, 1, 'One explicit revision request before reconciliation')
    assert.equal(await form.getByLabel('计划底库规模（逗号分隔）').inputValue(), '500')
    await form.getByRole('textbox', { name: '实验目标', exact: true }).fill('响应之后输入的新草稿，必须保留')
    if (failure === 503) {
      fixture.controls.receiptRead = 503
      await form.getByRole('button', { name: '核对修订结果', exact: true }).click()
      await form.getByText('读取失败，修订结果仍待核对。本地修改已保留。', { exact: true }).waitFor()
      assert.equal(await form.getByRole('button', { name: '重试原请求', exact: true }).count(), 0)
      fixture.controls.receiptRead = 200
    }
    await form.getByRole('button', { name: '核对修订结果', exact: true }).click()
    if (failure !== 'lost') {
      await form.getByRole('button', { name: '重试原请求', exact: true }).waitFor()
      fixture.controls.revisionWrite = 200
      await form.getByRole('button', { name: '重试原请求', exact: true }).click()
    }
    await form.getByRole('link', { name: '打开新尝试并审阅计划', exact: true }).waitFor()
    const after = state.writes.slice(before).filter(item => item.path.endsWith('/plan/revise-design'))
    assert.equal(after.length, failure === 'lost' ? 1 : 2)
    if (after.length === 2) assert.deepEqual(after[1].body, after[0].body, 'Retry must preserve request ID and exact submitted design')
    assert.equal(await form.getByRole('textbox', { name: '实验目标', exact: true }).inputValue(), '响应之后输入的新草稿，必须保留')
    assert.equal(fixture.runs['s4-blocked'].plan.version, 1)
    assert.deepEqual(fixture.runs['s4-blocked'].plan.experiment_design.planned_base_sizes, [2000])
    await form.getByRole('link', { name: '打开新尝试并审阅计划', exact: true }).click()
    await page.getByRole('button', { name: '批准此计划', exact: true }).waitFor()
    assert.equal(await page.getByRole('button', { name: '开始执行', exact: true }).count(), 0)
    assert.ok(state.writes.slice(before).every(item => !item.path.endsWith('/execute') && !item.path.endsWith('/plan/approve')))
    results.push({ failure, requests: after.length, preservedNewerDraft: true, separateApproval: true })
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/repro/s4-blocked`)
  await page.getByRole('button', { name: '修订实验条件', exact: true }).click()
  await page.getByRole('textbox', { name: '实验目标', exact: true }).waitFor()
  await page.screenshot({ path: `${output}/s4-design-revision-390.png`, scale: 'css', animations: 'disabled' })
  return { results, receiptReads: fixture.reads.filter(path => path.includes('/requests/')).length, revisions: fixture.controls.revisionCount }
}
