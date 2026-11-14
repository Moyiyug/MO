import assert from 'node:assert/strict'
import { installSettingsFlows } from '../settingsFlows.mjs'

export default async function settingsNetwork(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installSettingsFlows(page)
  const original = structuredClone(fixture.network)
  await page.goto(`${state.baseURL}/settings/network`)
  await page.getByRole('button', { name: '检测网络', exact: true }).click()
  await page.getByText('离线测试目标', { exact: true }).waitFor()
  assert.equal(state.writes.length, 1)
  assert.equal(state.writes[0].path, '/api/settings/network/detect')
  assert.deepEqual(fixture.network, original, 'Detection presents a recommendation without applying settings')
  await page.screenshot({ path: `${output}/s5-settings-network-detected-1440.png`, scale: 'css', animations: 'disabled' })
  fixture.controls.networkDetect = 503
  await page.getByRole('button', { name: '检测网络', exact: true }).click()
  await page.getByText(/检测没有完成|检测失败/).first().waitFor()
  assert.deepEqual(fixture.network, original)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-settings-network-failure-390.png`, scale: 'css', animations: 'disabled' })
  assert.equal(state.writes.length, 2)
  assert.ok(state.writes.every(write => write.path.endsWith('/detect')))
  return { detectionNeverSaves: true, failureKeepsConfiguration: true, allCallsIntercepted: true, writes: 2 }
}
