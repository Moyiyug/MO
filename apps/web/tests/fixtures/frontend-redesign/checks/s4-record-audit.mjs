import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'
import { addReproRecords } from '../reproRecords.mjs'

export default async function recordAudit(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  addReproRecords(fixture)
  const checks = []
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await page.goto(`${state.baseURL}/repro/s4-records`)
    await page.getByRole('tab', { name: '运行记录', exact: true }).click()
    await page.getByRole('tabpanel', { name: '运行记录', exact: true }).locator('summary').filter({ hasText: /^授权历史/ }).click()
    const audit = page.getByRole('region', { name: '授权历史', exact: true })
    await audit.waitFor()
    assert.equal(await audit.locator('.repro-audit-row').count(), 4)
    for (const [reason, object, expected] of [
      ['本次运行命令需要许可', 'python compare.py', '有工具返回记录'],
      ['下载额外资料需要许可', 'https://example.invalid/extra-data', '此请求已拒绝，未获执行授权'],
      ['已允许但没有工具返回记录', 'python pending_fixture.py', '未找到关联工具返回记录'],
      ['旧记录没有保存完整对象', '旧记录未保存授权对象', '旧记录未保存授权范围'],
    ]) {
      const row = audit.locator('.repro-audit-row').filter({ hasText: reason })
      await row.locator('summary').click()
      const text = await row.innerText()
      assert.ok(text.includes(object) && text.includes(expected), `${reason}: ${text}`)
      assert.ok(await row.locator('time').innerText(), 'Decision time remains readable')
      checks.push({ width, reason, object, expected })
    }
    assert.match(await audit.innerText(), /允许一次不代表命令已经执行/)
    await audit.locator('h2').scrollIntoViewIfNeeded()
    await page.screenshot({ path: `${output}/s4-record-audit-${width}.png`, scale: 'css', animations: 'disabled' })
  }
  // A fresh document reads the same durable server projection; persistence itself
  // is verified by the service/public-view tests, not claimed by this fixture.
  await page.reload()
  await page.getByRole('tab', { name: '运行记录', exact: true }).click()
  await page.getByRole('tabpanel', { name: '运行记录', exact: true }).locator('summary').filter({ hasText: /^授权历史/ }).click()
  const refreshed = page.getByRole('region', { name: '授权历史', exact: true })
  assert.equal(await refreshed.locator('.repro-audit-row').count(), 4)
  assert.equal(state.writes.length, 0)
  return { checks, decisionsAfterRefresh: 4, noWrites: true }
}
