import { installLearningFlows } from '../learningFlows.mjs'

export default async function guidedUnknownRecovery(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, guided } = await installLearningFlows(page)
  const session = guided.session
  guided.session = null
  state.data.settings.guided = true
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const region = page.getByRole('region', { name: '引导学习', exact: true })
  const goal = region.getByRole('textbox', { name: '学习目标', exact: true })
  const text = '断线后仍要保留的目标和验证范围'
  await goal.fill(text)
  controls.guidedRead = 503
  await region.getByRole('button', { name: '规划学习路线', exact: true }).click()
  await region.getByRole('button', { name: '核对路线状态', exact: true }).waitFor()
  if (!await region.getByRole('button', { name: '规划学习路线', exact: true }).isDisabled()) throw Error('Unknown start permits an immediate replay')
  controls.guidedRead = 200
  await region.getByRole('button', { name: '核对路线状态', exact: true }).click()
  await region.getByRole('button', { name: '保留输入并继续', exact: true }).click()
  if (await goal.inputValue() !== text || await region.getByRole('button', { name: '规划学习路线', exact: true }).isDisabled()) throw Error('Start recovery lost its draft or remained locked')
  if (state.writes.length !== 1) throw Error('Start read/continue automatically submitted again')
  await page.screenshot({ path: `${output}/guided-start-recovery-390.png`, animations: 'disabled', scale: 'css' })

  guided.session = session
  controls.guidedAction = 'lost'
  await page.reload()
  const answer = region.getByRole('textbox', { name: '你的回答', exact: true })
  const draft = '这个未被确认的答案必须仍可编辑。'
  await answer.fill(draft)
  await region.getByRole('button', { name: '提交', exact: true }).click()
  await region.getByRole('button', { name: '核对路线状态', exact: true }).click()
  await region.getByRole('button', { name: '保留输入并继续', exact: true }).click()
  if (await answer.inputValue() !== draft || await answer.getAttribute('readonly') !== null) throw Error('Action recovery lost its answer or remained locked')
  if (state.writes.length !== 2 || guided.session.phase !== 'checking' || guided.session.current_step !== 1) throw Error('Action read/continue repeated or advanced learning')
  await page.screenshot({ path: `${output}/guided-action-recovery-390.png`, animations: 'disabled', scale: 'css' })
  return { startDraftPreserved: true, answerDraftPreserved: true, explicitExitAfterRead: true, noAutomaticRetry: true, noAutomaticAdvance: true }
}
