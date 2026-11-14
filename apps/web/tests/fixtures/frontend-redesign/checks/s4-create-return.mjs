import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function createReturn(page) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  fixture.controls.createWrite = 'delayed'
  const results = []
  for (const newerDraft of [false, true]) {
    await page.goto(`${state.baseURL}/repro`)
    await page.getByRole('textbox', { name: '仓库地址', exact: true }).fill(`https://github.com/fixture/late-${newerDraft}`)
    await page.getByRole('button', { name: '预览来源', exact: true }).click()
    await page.getByRole('button', { name: '确认此来源', exact: true }).click()
    await page.locator('#repro-notes').fill('本次已经提交的目标。')
    const submitted = page.waitForRequest(request => new URL(request.url()).pathname === '/repro/runs' && request.method() === 'POST')
    await page.getByTestId('repro-start').click()
    await submitted
    if (newerDraft) await page.locator('#repro-notes').fill('发送后继续补充的目标，必须保留。')
    const nav = page.getByRole('navigation', { name: '复现工作台视图', exact: true })
    await nav.getByRole('link', { name: '历史记录', exact: true }).click()
    await page.getByRole('region', { name: '历史记录', exact: true }).waitFor()
    const historyUrl = page.url()
    const accepted = page.waitForResponse(response => new URL(response.url()).pathname === '/repro/runs' && response.request().method() === 'POST' && response.status() === 200)
    assert.ok(fixture.controls.releaseCreate)
    fixture.controls.releaseCreate()
    await accepted
    assert.equal(page.url(), historyUrl, 'A late creation must not redirect the reader out of history')
    await nav.getByRole('link', { name: '新建复现', exact: true }).click()
    const result = page.getByRole('link', { name: '查看已生成的计划', exact: true })
    await result.waitFor()
    if (newerDraft) assert.equal(await page.locator('#repro-notes').inputValue(), '发送后继续补充的目标，必须保留。')
    const href = await result.getAttribute('href')
    assert.ok(href.endsWith(`/s4-created-${fixture.controls.created}`))
    results.push({ newerDraft, href, keptHistoryRoute: true })
  }
  assert.equal(fixture.controls.created, 2)
  assert.equal(state.writes.filter(item => item.path === '/repro/runs').length, 2)
  return { results, noAutomaticRedirect: true, lateSuccessRemainsReachable: true }
}
