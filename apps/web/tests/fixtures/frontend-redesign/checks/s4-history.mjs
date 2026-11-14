import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function history(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  fixture.history[59].verdict = 'blocked'
  fixture.history[59].verification = { target_verified: true, kind: 'test_suite' }
  fixture.history[58].verdict = 'partially_reproduced'
  fixture.history[58].plan.target.kind = 'readme_example'
  fixture.history[58].verification = { target_verified: true, kind: 'readme_example' }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/repro?view=history`)
  const region = page.getByRole('region', { name: '历史记录', exact: true })
  const links = region.getByTestId('repro-run-link')
  await links.first().waitFor()
  const blocked = await links.filter({ hasText: '同仓库研究 60' }).innerText()
  const partial = await links.filter({ hasText: '同仓库研究 59' }).innerText()
  assert.ok(blocked.includes('验收受阻') && blocked.includes('目标测试已验证'))
  assert.ok(partial.includes('部分验证') && partial.includes('示例已验证'))
  const pages = []
  for (;;) {
    const ids = await links.evaluateAll(elements => elements.map(element => new URL(element.href).pathname.split('/').at(-1)))
    pages.push(ids)
    const next = region.getByRole('button', { name: '下一页', exact: true })
    if (!await next.isEnabled()) break
    const first = ids[0]
    await next.click()
    await page.waitForFunction(previous => document.querySelector('[data-testid="repro-run-link"]')?.getAttribute('href')?.split('/').at(-1) !== previous, first)
    await links.first().waitFor()
  }
  assert.deepEqual(pages.map(items => items.length), [25, 25, 10])
  assert.equal(new Set(pages.flat()).size, 60)
  assert.equal(pages.flat().at(-1), 's4-history-01')

  await region.getByRole('textbox', { name: '搜索复现历史', exact: true }).fill('最早记录独有检索词')
  await region.getByRole('button', { name: '搜索', exact: true }).click()
  await page.waitForFunction(() => document.querySelectorAll('[data-testid="repro-run-link"]').length === 1)
  await links.filter({ hasText: '最早记录独有检索词' }).waitFor()
  assert.equal(await links.count(), 1)
  assert.equal(new URL(page.url()).searchParams.has('cursor'), false)
  assert.ok(fixture.reads.some(path => new URL(path, state.baseURL).searchParams.get('q') === '最早记录独有检索词'))
  await page.screenshot({ path: `${output}/s4-history-search-390.png`, scale: 'css', animations: 'disabled' })

  await region.getByRole('textbox', { name: '搜索复现历史', exact: true }).fill('')
  await region.getByRole('combobox', { name: '运行状态', exact: true }).selectOption('running')
  await region.getByRole('button', { name: '搜索', exact: true }).click()
  await page.waitForFunction(() => document.querySelectorAll('[data-testid="repro-run-link"]').length === 3)
  const filteredUrl = page.url()
  const selected = links.last()
  const selectedHref = await selected.getAttribute('href')
  await selected.click()
  await page.getByTestId('repro-workbench').waitFor()
  await page.goBack()
  await links.last().waitFor()
  assert.equal(page.url(), filteredUrl)
  assert.equal(await region.getByRole('combobox', { name: '运行状态', exact: true }).inputValue(), 'running')
  assert.equal(await links.last().getAttribute('href'), selectedHref)

  await page.goto(`${state.baseURL}/repro?view=history`)
  await links.nth(14).waitFor()
  await links.nth(14).scrollIntoViewIfNeeded()
  const beforeScroll = await page.evaluate(() => Math.max(scrollY, ...[...document.querySelectorAll('*')].map(element => element.scrollTop)))
  assert.ok(beforeScroll > 100, 'Fixture must genuinely scroll the history list')
  await links.nth(14).click()
  await page.getByTestId('repro-workbench').waitFor()
  await page.goBack()
  await links.nth(14).waitFor()
  await page.waitForFunction(() => Math.max(scrollY, ...[...document.querySelectorAll('*')].map(element => element.scrollTop)) > 100)
  const afterScroll = await page.evaluate(() => Math.max(scrollY, ...[...document.querySelectorAll('*')].map(element => element.scrollTop)))
  assert.ok(Math.abs(beforeScroll - afterScroll) < 80, `Reading position moved: ${beforeScroll} → ${afterScroll}`)

  fixture.controls.listRead = 503
  await page.goto(`${state.baseURL}/repro?view=history&q=error-fixture`)
  await region.getByRole('alert').waitFor()
  assert.equal(await region.getByText('还没有记录。', { exact: true }).count(), 0)
  assert.equal(await region.getByText('没有匹配记录', { exact: true }).count(), 0)
  fixture.controls.listRead = 200
  await region.getByRole('button', { name: /重试/ }).click()
  await region.getByText(/没有匹配/).waitFor()
  assert.equal(state.writes.length, 0)
  return { pageSizes: pages.map(items => items.length), uniqueRecords: 60, targetAndOverallVerdictSeparate: true, fullRangeSearch: true, filterReturned: true, beforeScroll, afterScroll, readErrorDistinctFromEmpty: true, noWrites: true }
}
