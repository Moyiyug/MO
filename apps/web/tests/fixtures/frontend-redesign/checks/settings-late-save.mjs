import { installLearningFlows } from '../learningFlows.mjs'

export default async function settingsLateSave(page, { output, lostResponse = false }) {
  const state = page.__frontendAcceptance
  const { controls } = await installLearningFlows(page)
  controls.settingsWrite = lostResponse ? 'delayedLost' : 'delayed'
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  await page.getByRole('button', { name: '对话设置', exact: true }).click()
  await page.getByRole('menuitem', { name: '学习目标与对话设置', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '学习目标与对话设置', exact: true })
  const goal = dialog.getByRole('textbox', { name: '我想搞懂什么', exact: true })
  const first = '先保存的学习目标'
  const newer = '请求期间补充的新目标，不应被迟到成功关闭或丢弃'
  await goal.fill(first)
  const requested = page.waitForRequest(request => request.url().endsWith('/settings') && request.method() === 'PATCH')
  await dialog.getByRole('button', { name: '保存', exact: true }).click()
  await requested
  await goal.fill(newer)
  const saved = lostResponse
    ? page.waitForEvent('requestfailed', { predicate: request => request.url().endsWith('/settings') && request.method() === 'PATCH' })
    : page.waitForResponse(response => response.url().endsWith('/settings') && response.request().method() === 'PATCH')
  controls.releaseSettings()
  await saved
  await dialog.getByText(/未保存|尚未保存/).first().waitFor()
  if (await goal.inputValue() !== newer || !await dialog.isVisible()) throw Error('Late settings save discarded more recent edits')
  await page.screenshot({ path: `${output}/settings-${lostResponse ? 'lost' : 'late'}-save-390.png`, animations: 'disabled', scale: 'css' })
  controls.settingsWrite = 200
  await dialog.getByRole('button', { name: '保存', exact: true }).click()
  await dialog.waitFor({ state: 'hidden' })
  const writes = state.writes.filter(write => write.path.endsWith('/settings'))
  if (writes.length !== 2 || writes[0].body.expected_revision !== 1 || writes[1].body.expected_revision !== 2 || state.data.settings.goal !== newer) throw Error(`Settings revision or content mismatch: ${JSON.stringify(writes)}`)
  return { lostResponse, lateSuccessKeepsDialogAndNewerText: true, nextSaveUsesConfirmedRevision: true, writes: writes.length }
}
