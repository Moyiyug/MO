import { installLearningFlows } from '../learningFlows.mjs'

export default async function guidedConfirmedFailure(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, guided } = await installLearningFlows(page)
  const original = structuredClone(guided.session)
  state.data.settings.guided = true
  await page.setViewportSize({ width: 390, height: 844 })
  const results = []
  for (const mode of ['serverFailedLost', 'partialFailedLost']) {
    guided.session = structuredClone(original)
    controls.guidedAction = mode
    await page.goto(`${state.baseURL}/agent/fx-notebook`)
    const region = page.getByRole('region', { name: '引导学习', exact: true })
    const answer = region.getByRole('textbox', { name: '你的回答', exact: true })
    const draft = '服务端确认失败时需要保留的学习答案'
    await answer.fill(draft)
    await region.getByRole('button', { name: '提交', exact: true }).click()
    await region.getByText(mode === 'serverFailedLost' ? '批改失败，请再提交一次。' : '提示生成失败，请再点一次。', { exact: true }).first().waitFor()
    await page.waitForFunction(() => !document.querySelector('textarea[aria-label="你的回答"]')?.readOnly)
    if (await region.getByRole('button', { name: '核对路线状态', exact: true }).count()) throw Error('Confirmed server failure is still treated as an unknown result')
    if (mode === 'serverFailedLost' && await answer.inputValue() !== draft) throw Error('Confirmed failed grade lost answer')
    if (mode === 'partialFailedLost') await region.getByText('评分已经记录，还需要补充评价边界。', { exact: true }).waitFor()
    results.push({ mode, attempts: guided.session.attempts, currentStep: guided.session.current_step })
    await page.screenshot({ path: `${output}/guided-${mode}-390.png`, animations: 'disabled', scale: 'css' })
  }
  if (state.writes.length !== 2 || results[0].attempts !== 0 || results[1].attempts !== 1) throw Error('Reading known failures caused a repeated grade')
  return { results, inputRetainedForFailedGrade: true, partialGradePreserved: true, noAutomaticRetry: true }
}
