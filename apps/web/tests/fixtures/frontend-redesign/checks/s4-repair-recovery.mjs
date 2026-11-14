import assert from 'node:assert/strict'
import { installReproFlows } from '../reproFlows.mjs'

export default async function repairRecovery(page) {
  const state = page.__frontendAcceptance
  const fixture = await installReproFlows(page)
  const nav = page.getByRole('navigation', { name: '复现工作台视图', exact: true })
  const noRepairAction = async () => {
    assert.equal(await page.locator('[data-testid="repro-root-repair"]:visible:enabled').count(), 0)
    assert.equal(await page.locator('[data-testid="repro-root-repair-go"]:visible:enabled').count(), 0)
  }
  const openAndConfirm = async () => {
    await page.getByTestId('repro-root-repair').click()
    await page.getByTestId('repro-root-repair-go').click()
  }
  const returnThroughHistory = async () => {
    await nav.getByRole('link', { name: '历史记录', exact: true }).click()
    await page.getByRole('region', { name: '历史记录', exact: true }).waitFor()
    await nav.getByRole('link', { name: '新建复现', exact: true }).click()
    await page.getByRole('textbox', { name: '仓库地址', exact: true }).waitFor()
  }

  fixture.controls.rootFallback = true
  fixture.controls.repairConfirmWrite = 'delayed'
  await page.goto(`${state.baseURL}/repro`)
  await openAndConfirm()
  await returnThroughHistory()
  await noRepairAction()
  assert.equal(state.writes.filter(item => item.path.endsWith('/workspace-root/repair') && item.body.confirm).length, 1)
  const accepted = page.waitForResponse(response => new URL(response.url()).pathname.endsWith('/workspace-root/repair') && response.request().postDataJSON()?.confirm && response.status() === 200)
  assert.ok(fixture.controls.releaseRepair)
  fixture.controls.releaseRepair()
  await accepted
  await page.getByText(/已修复|工作区已可用/).first().waitFor()
  assert.equal(fixture.controls.repairs, 1)

  fixture.controls.rootFallback = true
  fixture.controls.repairConfirmWrite = 'notReceived'
  await page.goto(`${state.baseURL}/repro`)
  await openAndConfirm()
  await page.getByText(/暂时无法确认/).first().waitFor()
  await returnThroughHistory()
  await noRepairAction()
  fixture.controls.listRead = 503
  const failedRead = page.waitForResponse(response => new URL(response.url()).pathname === '/repro/runs' && response.request().method() === 'GET' && response.status() === 503)
  await page.getByRole('button', { name: '重新读取工作区配置', exact: true }).last().click()
  await failedRead
  await noRepairAction()
  fixture.controls.listRead = 200
  const freshRead = page.waitForResponse(response => new URL(response.url()).pathname === '/repro/runs' && response.request().method() === 'GET' && response.status() === 200)
  await page.getByRole('button', { name: '重新读取工作区配置', exact: true }).last().click()
  await freshRead
  await noRepairAction()

  fixture.controls.repairConfirmWrite = 200
  fixture.controls.repairResult = { ok: false, root: 'fixture-workspace', message: 'PRIVATE_REPAIR_FAILURE', backup: 'C:/private/fixture-backup.acl', rolled_back: false, steps: [{ step: 'grant', cmd: 'PRIVATE_REPAIR_COMMAND', exit: 0, output: 'PRIVATE_REPAIR_OUTPUT' }, { step: 'rollback', cmd: 'PRIVATE_REPAIR_COMMAND', exit: 1, output: 'PRIVATE_REPAIR_OUTPUT' }] }
  await page.goto(`${state.baseURL}/repro`)
  await openAndConfirm()
  await page.getByText(/人工|手动/).first().waitFor()
  const text = await page.locator('body').innerText()
  assert.ok(!text.includes('PRIVATE_REPAIR') && !text.includes('C:/private/fixture-backup.acl'))
  assert.equal(state.writes.filter(item => item.path.endsWith('/workspace-root/repair') && item.body.confirm).length, 3)
  return { pendingSurvivesNavigation: true, unknownCannotReconfirm: true, failedConfigReadKeepsLock: true, fallbackDoesNotProveNoAcceptance: true, rollbackFailureShownSafely: true }
}
