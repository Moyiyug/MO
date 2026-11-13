import { installLearningFlows } from '../learningFlows.mjs'

export default async function guidedDelayedConfirmation(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, guided } = await installLearningFlows(page)
  controls.guidedAction = 'lost'
  state.data.settings.guided = true
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const region = page.getByRole('region', { name: '引导学习', exact: true })
  const answer = region.getByRole('textbox', { name: '你的回答', exact: true })
  const draft = '稍后才读到这次回答的批改结果。'
  await answer.fill(draft)
  await region.getByRole('button', { name: '提交', exact: true }).click()
  await region.getByRole('button', { name: '核对路线状态', exact: true }).click()
  await region.getByRole('button', { name: '保留输入并继续', exact: true }).click()
  // The original action finishes after the unmatched read; phase and step are unchanged.
  guided.session.attempts = 1
  guided.session.updated_at = '2026-11-13T00:00:04Z'
  guided.session.feedback.push({ answer: draft, verdict: 'wrong', score: 0, text: '原来的回答已经批改，请补充评价边界。', missing: ['评价边界'] })
  await region.getByRole('button', { name: '提交', exact: true }).click()
  await region.getByText('原来的回答已经批改，请补充评价边界。', { exact: true }).waitFor()
  if (state.writes.length !== 1) throw Error('Retry preflight read confirmed the original action but still replayed it')
  if (guided.session.attempts !== 1 || guided.session.current_step !== 1) throw Error('Confirmation consumed another attempt or advanced learning')
  await page.screenshot({ path: `${output}/guided-delayed-confirmation-390.png`, animations: 'disabled', scale: 'css' })
  return { originalResultConfirmedBeforeRetry: true, samePhaseResultRecognized: true, noDuplicateAttempt: true }
}
