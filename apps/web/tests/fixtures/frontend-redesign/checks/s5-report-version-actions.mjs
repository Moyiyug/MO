import assert from 'node:assert/strict'
import { installTaskFlows } from '../taskFlows.mjs'
import { installResearchFlows } from '../researchFlows.mjs'

export default async function reportVersionActions(page, { output }) {
  const state = page.__frontendAcceptance
  await installTaskFlows(page)
  const fixture = await installResearchFlows(page)
  fixture.controls.quality = 'supported'
  fixture.controls.readerContract = 'reader-support-v2'
  await page.goto(`${state.baseURL}/tasks/s5-report/report/conclusion?version=1`)
  const version = page.getByRole('combobox', { name: '选择报告版本', exact: true })
  await version.waitFor()
  assert.equal(await version.inputValue(), '1')
  const regenerate = page.getByRole('button', { name: '定向再生成本节', exact: true })
  assert.equal(await regenerate.isDisabled(), true)
  await version.selectOption('2')
  await page.waitForFunction(() => location.search.includes('version=2'))
  await regenerate.click()
  let dialog = page.getByRole('dialog', { name: '定向再生成结论与范围', exact: true })
  const feedbackText = '保留固定输入的边界，明确未执行范围。'
  await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).fill(feedbackText)
  const prepare = async () => {
    const before = state.writes.length
    await dialog.getByRole('button', { name: '预览再生成计划', exact: true }).click()
    await dialog.getByRole('region', { name: '再生成预览', exact: true }).waitFor()
    assert.equal(state.writes.length, before + 1)
    assert.equal(state.writes.at(-1).body.target_kind, 'section')
    assert.equal(state.writes.at(-1).body.target_key, 'conclusion')
    assert.equal(state.writes.at(-1).body.base_version, 2)
    await dialog.getByRole('button', { name: '批准再生成计划', exact: true }).click()
    await page.waitForFunction(() => [...document.querySelectorAll('[role="dialog"] button')].some(button => button.textContent.trim() === '执行再生成' && !button.disabled))
    assert.equal(state.writes.length, before + 2)
    assert.equal(fixture.controls.latestVersion, 2, 'Approval does not execute')
  }
  await prepare()
  await dialog.getByRole('button', { name: '执行再生成', exact: true }).click()
  await page.getByText(/已有更新|版本.*冲突|版本已经更新|内容已经更新/).first().waitFor()
  assert.equal(await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).inputValue(), feedbackText)
  assert.equal(state.writes.length, 3)
  assert.equal(fixture.controls.latestVersion, 2)
  await page.screenshot({ path: `${output}/s5-section-conflict-1440.png`, scale: 'css', animations: 'disabled' })
  fixture.controls.regenerate = 200
  await dialog.getByRole('button', { name: '核对最新版本并保留反馈', exact: true }).click()
  assert.equal(await dialog.getByRole('textbox', { name: '再生成反馈', exact: true }).inputValue(), feedbackText)
  await prepare()
  await dialog.getByRole('button', { name: '执行再生成', exact: true }).click()
  await page.waitForFunction(() => location.search.includes('version=3'))
  assert.equal(fixture.controls.latestVersion, 3)
  assert.equal(fixture.artifacts.decision_memo.length, 3)
  assert.equal(state.writes.length, 6)
  await version.selectOption('1')
  await page.waitForFunction(() => location.search.includes('version=1'))
  assert.equal(await regenerate.isDisabled(), true, 'History remains readable and immutable after regeneration')
  await page.getByRole('link', { name: '返回报告总览', exact: true }).click()
  await page.getByRole('article', { name: '研究报告正文', exact: true }).waitFor()
  assert.equal(await page.getByRole('button', { name: '确认报告版本 1', exact: true }).isDisabled(), true, 'Old report cannot borrow latest quality result')
  await page.getByRole('combobox', { name: '选择报告版本', exact: true }).selectOption('3')
  const confirm = page.getByRole('button', { name: '确认报告版本 3', exact: true })
  await confirm.waitFor()
  assert.equal(await confirm.isEnabled(), true)
  const confirmed = page.waitForResponse(response => response.url().endsWith('/confirm-report') && response.request().method() === 'POST')
  await confirm.click()
  await confirmed
  assert.equal(state.writes.length, 7)
  assert.deepEqual(state.writes.at(-1).body, { snapshot_version: 3 })
  const exported = page.waitForResponse(response => new URL(response.url()).pathname.endsWith('/export'))
  await page.getByRole('button', { name: '导出 Markdown', exact: true }).first().click()
  const response = await exported
  assert.equal(new URL(response.url()).searchParams.get('version'), '3')
  assert.equal(state.writes.length, 8)
  return { conflictRetainsFeedback: true, explicitPreviewApprovalAndExecution: true, regenerationCreatesVersion: true, historyImmutable: true, confirmationMatchesSnapshot: true, exportSelectedVersion: 3, writes: 8 }
}
