import { installLearningFlows } from '../learningFlows.mjs'

export default async function guidedHintRecovery(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, guided } = await installLearningFlows(page)
  state.data.settings.guided = true
  controls.guidedAction = 'hintLost'
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const region = page.getByRole('region', { name: '引导学习', exact: true })
  const answer = region.getByRole('textbox', { name: '你的回答', exact: true })
  await answer.fill('给我一个提示')
  await region.getByRole('button', { name: '提交', exact: true }).click()
  await region.getByText('先考虑输入边界和比较条件。', { exact: true }).waitFor()
  const read = region.getByRole('button', { name: '核对路线状态', exact: true })
  if (await read.count()) await read.click()
  await page.waitForFunction(() => !document.querySelector('textarea[aria-label="你的回答"]')?.readOnly)
  await answer.fill('读取到提示以后继续填写答案。')
  if (await region.getByRole('button', { name: '提交', exact: true }).isDisabled()) throw Error('Confirmed hint leaves the answer frozen')
  if (guided.session.phase !== 'checking' || guided.session.current_step !== 1 || state.writes.length !== 1 || state.writes[0].body.action !== 'answer') throw Error('Hint recovery advanced or repeated a write')
  await page.screenshot({ path: `${output}/guided-hint-recovery-390.png`, animations: 'disabled', scale: 'css' })
  return { hintCommandConfirmedFromServer: true, answerEditable: true, sameStep: true, noAutomaticRetry: true }
}
