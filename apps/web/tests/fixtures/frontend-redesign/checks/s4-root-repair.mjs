import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function rootRepair(page) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  fixture.controls.rootConfigured = false
  await page.goto(`${state.baseURL}/repro`)
  await page.getByText('需要配置复现工作区', { exact: true }).waitFor()
  assert.equal(state.writes.length, 0)
  await page.getByRole('textbox', { name: '仓库地址', exact: true }).fill('https://github.com/fixture/no-workspace')
  await page.getByRole('button', { name: '预览来源', exact: true }).click()
  await page.getByRole('button', { name: '确认此来源', exact: true }).click()
  assert.equal(await page.getByTestId('repro-start').isEnabled(), false)
  assert.ok(state.writes.every(item => item.path.endsWith('/sources/preview')))

  fixture.controls.rootConfigured = true
  fixture.controls.rootFallback = true
  fixture.controls.repairWrite = 503
  await page.reload()
  await page.getByTestId('repro-root-repair').click()
  await page.getByRole('alert').waitFor()
  assert.equal(await page.getByTestId('repro-root-repair-go').count(), 0)
  fixture.controls.repairWrite = 200
  await page.getByTestId('repro-root-repair').click()
  await page.getByTestId('repro-root-repair-confirm').waitFor()
  const previews = state.writes.filter(item => item.path.endsWith('/workspace-root/repair'))
  assert.equal(previews.length, 2)
  assert.ok(previews.every(item => item.body.dry_run === true && !item.body.confirm))
  await page.getByTestId('repro-root-repair-go').click()
  await page.getByTestId('repro-root-repair-result').waitFor()
  const writes = state.writes.filter(item => item.path.endsWith('/workspace-root/repair'))
  assert.equal(writes.length, 3)
  assert.deepEqual(writes[2].body, { path: 'fixture-workspace', confirm: true })
  assert.ok(!/Traceback|API_KEY|secret-token/.test(await page.locator('body').innerText()))
  return { unconfiguredStopsCreation: true, failedPreviewRecoverable: true, exactObjectConfirmed: true, readsDoNotRepair: true }
}
