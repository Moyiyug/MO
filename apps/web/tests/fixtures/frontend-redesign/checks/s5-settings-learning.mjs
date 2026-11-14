import assert from 'node:assert/strict'
import { installSettingsFlows } from '../settingsFlows.mjs'

export default async function settingsLearning(page, { output }) {
  const state = page.__frontendAcceptance
  const fixture = await installSettingsFlows(page)
  await page.goto(`${state.baseURL}/settings/learning`)
  const section = page.locator('#settings-learning')
  await section.waitFor()
  const waitWrite = () => page.waitForResponse(response => response.url().endsWith('/api/settings/learning-preferences') && response.request().method() !== 'GET')
  let response = waitWrite()
  await section.getByRole('radio', { name: '工程思路', exact: true }).check()
  await response
  await page.waitForFunction(() => ![...document.querySelectorAll('#settings-learning input')].some(input => input.disabled))
  response = waitWrite()
  await section.getByRole('combobox', { name: '我的水平', exact: true }).selectOption('intermediate')
  await response
  response = waitWrite()
  await section.getByRole('group', { name: '回复长度', exact: true }).getByRole('button', { name: '详细', exact: true }).click()
  await response
  response = waitWrite()
  await section.getByRole('switch', { name: '默认开启导师模式', exact: true }).click()
  await response
  assert.deepEqual(fixture.preferences, { lens: 'engineering', level: 'intermediate', response_length: 'longer', chat_mode: 'tutor', revision: 5 })
  assert.equal(state.writes.length, 4)
  assert.deepEqual(state.writes.map(write => write.body.expected_revision), [1, 2, 3, 4])
  fixture.controls.learningWrite = 409
  response = waitWrite()
  await section.getByRole('combobox', { name: '我的水平', exact: true }).selectOption('expert')
  await response
  await section.getByRole('button', { name: '载入最新设置', exact: true }).waitFor()
  assert.equal(await section.getByRole('combobox', { name: '我的水平', exact: true }).inputValue(), 'expert', 'Conflict preserves local field choice')
  assert.equal(fixture.preferences.level, 'intermediate')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: `${output}/s5-settings-learning-conflict-390.png`, scale: 'css', animations: 'disabled' })
  await section.getByRole('button', { name: '载入最新设置', exact: true }).click()
  await page.waitForFunction(() => document.querySelector('select[aria-label="我的水平"]')?.value === 'intermediate')
  assert.equal(state.writes.length, 5, 'Reading latest settings cannot save or change existing notebooks')
  assert.ok(state.writes.every(write => write.path === '/api/settings/learning-preferences'))
  return { allFourFieldsRevisionBound: true, conflictPreservesDraft: true, loadingLatestExplicit: true, newNotebookDefaultsOnly: true, writes: 5 }
}
