import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function continuationReceipt(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  const results = []
  for (const failure of [503, 409, 'notReceived', 'lost']) {
    fixture.runs['s4-done'] = fixture.run('s4-done', 'done')
    fixture.controls.continueWrite = failure
    const before = state.writes.length, acceptedBefore = fixture.controls.acceptedContinue
    await page.goto(`${state.baseURL}/repro/s4-done`)
    const field = page.getByRole('textbox', { name: '继续指示', exact: true })
    const text = `继续核对固定范围。${'尚无运行证据时保留待验证结论。'.repeat(12)}`
    await field.fill(text)
    await page.getByRole('button', { name: '继续', exact: true }).click()
    await page.getByRole('button', { name: '核对运行状态', exact: true }).waitFor()
    assert.equal(await field.inputValue(), text)
    await field.fill('请求之后输入的新说明')
    const sent = state.writes.slice(before).filter(item => item.path.endsWith('/continue'))
    assert.equal(sent.length, 1)
    assert.ok(sent[0].body.client_request_id)
    if (failure === 503) {
      fixture.controls.receiptRead = 503
      await page.getByRole('button', { name: '核对运行状态', exact: true }).click()
      await page.getByText('读取失败，结果仍待核对。', { exact: true }).waitFor()
      assert.equal(await page.getByRole('button', { name: '重试原请求', exact: true }).count(), 0)
      fixture.controls.receiptRead = 200
    }
    await page.getByRole('button', { name: '核对运行状态', exact: true }).click()
    if (failure !== 'lost') {
      await page.getByRole('button', { name: '重试原请求', exact: true }).waitFor()
      fixture.controls.continueWrite = 200
      await page.getByRole('button', { name: '重试原请求', exact: true }).click()
    }
    await page.waitForFunction(() => !document.querySelector('.repro-action-feedback'))
    assert.equal(await field.inputValue(), '请求之后输入的新说明')
    const after = state.writes.slice(before).filter(item => item.path.endsWith('/continue'))
    assert.equal(after.length, failure === 'lost' ? 1 : 2)
    if (after.length === 2) assert.deepEqual(after[1].body, after[0].body)
    assert.equal(fixture.controls.acceptedContinue - acceptedBefore, 1)
    results.push({ failure, requests: after.length, accepted: 1, newerDraftRetained: true })
  }
  fixture.runs['s4-done'] = fixture.run('s4-done', 'done')
  fixture.controls.continueWrite = 'delayedLost'
  await page.goto(`${state.baseURL}/repro/s4-done`)
  const field = page.getByRole('textbox', { name: '继续指示', exact: true })
  await field.fill('提交期间原稿')
  await page.getByRole('button', { name: '继续', exact: true }).click()
  await field.fill('迟到响应不能覆盖这段文字')
  const deadline = Date.now() + 5000
  while (!fixture.controls.release && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 20))
  assert.ok(fixture.controls.release, 'Delayed request reached the offline handler')
  fixture.controls.release()
  await page.getByRole('button', { name: '核对运行状态', exact: true }).click()
  await page.waitForFunction(() => !document.querySelector('.repro-action-feedback'))
  assert.equal(await field.inputValue(), '迟到响应不能覆盖这段文字')
  await page.screenshot({ path: `${output}/s4-continue-receipt.png`, scale: 'css', animations: 'disabled' })
  return { results, delayedResponsePreservesDraft: true, receiptReads: fixture.reads.filter(path => path.includes('/requests/')).length }
}
