import assert from 'node:assert/strict'
import { installSettingsFlows } from '../settingsFlows.mjs'

// Contract preparation for T16: apply exactly the reviewed recommendation,
// keeping custom trust ranges. Final UI labels are reconciled after freeze.
export default async function networkApply(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installSettingsFlows(page)
  Object.assign(fixture.network, { fake_ip_ranges: '198.19.0.0/24', trust_fake_ip: false, effective_trust_fake_ip: false })
  fixture.networkReport.recommendation = { mode: 'custom', proxy_url: 'http://127.0.0.1:7897', trust_fake_ip: false, reason: '本次离线检测建议，等待明确应用。' }
  const original = structuredClone(fixture.network)
  const reviewed = structuredClone(fixture.networkReport.recommendation)
  await page.goto(`${state.baseURL}/settings/network`)
  await page.getByRole('button', { name: '检测网络', exact: true }).click()
  await page.getByText('离线测试目标', { exact: true }).waitFor()
  assert.deepEqual(fixture.network, original)
  assert.equal(state.writes.length, 1)
  // The next server detection would now propose something different. Applying
  // this displayed result must not silently detect/apply that later result.
  fixture.networkReport.recommendation = { mode: 'direct', proxy_url: '', trust_fake_ip: true, reason: '后来产生的不同建议，不应被当前确认代替。' }
  await page.getByRole('button', { name: '应用本次建议', exact: true }).click()
  await page.getByText(/已应用|保存成功|已保存/).first().waitFor()
  assert.equal(state.writes.length, 2)
  assert.equal(state.writes[1].method, 'PUT')
  assert.equal(state.writes[1].path, '/api/settings/network')
  assert.equal(state.writes[1].body.mode, reviewed.mode)
  assert.equal(state.writes[1].body.proxy_url, reviewed.proxy_url)
  assert.equal(state.writes[1].body.trust_fake_ip, reviewed.trust_fake_ip)
  assert.equal(fixture.network.fake_ip_ranges, original.fake_ip_ranges)
  assert.equal(fixture.network.effective_trust_fake_ip, false)
  assert.equal(state.writes.filter(write => write.path.endsWith('/detect')).length, 1)
  assert.ok(state.writes.every(write => !write.path.endsWith('/apply-recommended')))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-settings-network-reviewed-390.png`, scale: 'css', animations: 'disabled' })
  return { detectionDoesNotSave: true, appliesDisplayedValues: true, noHiddenRedetection: true, customRangesRetained: true, trustNotSilentlyExpanded: true, writes: 2 }
}
