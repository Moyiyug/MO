import { installLearningFlows } from '../learningFlows.mjs'

export default async function guidedModeDrafts(page, { output }) {
  const state = page.__frontendAcceptance
  const { guided, controls } = await installLearningFlows(page)
  const session = guided.session
  await page.setViewportSize({ width: 390, height: 844 })
  const results = []
  for (const kind of ['goal', 'answer']) {
    state.data.settings.guided = true
    guided.session = kind === 'goal' ? null : session
    await page.goto(`${state.baseURL}/agent/fx-notebook`)
    const label = kind === 'goal' ? '学习目标' : '你的回答'
    const input = page.getByRole('textbox', { name: label, exact: true })
    const draft = `${label}：切换学习方式后仍要保留的未提交中文内容。`
    await input.fill(draft)
    await page.getByRole('radio', { name: '对话', exact: true }).click()
    await page.locator('.mo-nb-chat-scroll').waitFor()
    await page.getByRole('radio', { name: '引导学习', exact: true }).click()
    await input.waitFor()
    results.push({ kind, expected: draft, actual: await input.inputValue() })
    await page.screenshot({ path: `${output}/guided-mode-${kind}-390.png`, animations: 'disabled', scale: 'css' })
  }
  if (state.writes.length !== 4 || state.writes.some(write => write.path !== '/api/notebooks/fx-notebook/settings')) throw Error('Mode switch submitted learning work')
  if (results.some(result => result.actual !== result.expected)) throw Error(`Guided mode switch lost draft: ${JSON.stringify(results)}`)
  controls.guidedAction = 'lost'
  const region = page.getByRole('region', { name: '引导学习', exact: true })
  await region.getByRole('button', { name: '提交', exact: true }).click()
  await region.getByRole('button', { name: '核对路线状态', exact: true }).waitFor()
  await page.getByRole('radio', { name: '对话', exact: true }).click()
  await page.locator('.mo-nb-chat-scroll').waitFor()
  await page.getByRole('radio', { name: '引导学习', exact: true }).click()
  const answer = region.getByRole('textbox', { name: '你的回答', exact: true })
  await answer.waitFor()
  if (await answer.inputValue() !== results[1].expected || (!await answer.isDisabled() && await answer.getAttribute('readonly') === null)) throw Error('Mode switch lost uncertain answer ownership')
  controls.guidedRead = 503
  const failedRead = page.waitForResponse(response => response.url().endsWith('/guided') && response.status() === 503)
  await region.getByRole('button', { name: '核对路线状态', exact: true }).click()
  await failedRead
  if (!await region.getByRole('button', { name: '提交', exact: true }).isDisabled()) throw Error('Failed route read unlocked uncertain answer')
  controls.guidedRead = 200
  await region.getByRole('button', { name: '核对路线状态', exact: true }).click()
  await region.getByRole('button', { name: '保留输入并继续', exact: true }).click()
  if (await answer.inputValue() !== results[1].expected) throw Error('Uncertain mode recovery discarded draft')
  const learningWrites = state.writes.filter(write => write.path !== '/api/notebooks/fx-notebook/settings')
  if (state.writes.length !== 7 || learningWrites.length !== 1 || !learningWrites[0].path.endsWith('/guided/action')) throw Error('Mode recovery repeated learning work')
  await page.screenshot({ path: `${output}/guided-mode-unknown-390.png`, animations: 'disabled', scale: 'css' })
  return { results, settingsWrites: 6, explicitAnswerWrites: 1, unknownOwnershipPreserved: true, noAutomaticLearningSubmission: true }
}
