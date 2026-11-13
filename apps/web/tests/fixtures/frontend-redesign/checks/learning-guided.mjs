import { installLearningFlows } from '../learningFlows.mjs'

export default async function learningGuided(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, guided } = await installLearningFlows(page)
  state.data.settings.guided = true
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const region = page.getByRole('region', { name: '引导学习', exact: true })
  await region.getByText('查看完整目标', { exact: true }).click()
  await region.getByText(guided.session.goal, { exact: true }).waitFor()
  await region.getByText('收起完整目标', { exact: true }).click()
  await region.locator('.m3-guided-route > summary').click()
  await region.getByRole('navigation', { name: '学习路线', exact: true }).waitFor()
  await region.locator('.m3-guided-route > summary').click()
  const answer = region.getByRole('textbox', { name: '你的回答', exact: true })
  await answer.fill('固定相同输入、评价方法和停止条件。')
  await answer.dispatchEvent('compositionstart')
  await answer.dispatchEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 229, isComposing: true, bubbles: true })
  await answer.dispatchEvent('compositionend')
  if (state.writes.length) throw Error('Synthetic IME selection submitted guided answer')
  await region.getByRole('button', { name: '提交', exact: true }).click()
  await region.getByRole('alert').first().waitFor()
  if (await answer.inputValue() !== '固定相同输入、评价方法和停止条件。') throw Error('Guided failure lost answer')
  const next = region.getByRole('button', { name: '下一步', exact: true })
  if (guided.session.current_step !== 1 || (await next.count() && !await next.isDisabled())) throw Error('Failed answer allows learning to advance')
  await page.screenshot({ path: `${output}/guided-failure-390.png`, animations: 'disabled', scale: 'css' })
  controls.guidedAction = 200
  await region.getByRole('button', { name: '提交', exact: true }).click()
  await region.getByText('已说明输入范围和评价方法。', { exact: true }).waitFor()
  await region.getByRole('button', { name: '下一步', exact: true }).waitFor()
  if (guided.session.current_step !== 1 || state.writes.length !== 2 || state.writes.some(write => write.body.action !== 'answer')) throw Error('Learning advanced without explicit action')
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  if (overflow > 1) throw Error(`Guided long content overflow ${overflow}`)
  await page.screenshot({ path: `${output}/guided-feedback-390.png`, animations: 'disabled', scale: 'css' })
  return { fullGoalReachable: true, routeOptionalAndReadable: true, syntheticCompositionProtected: true, failedAnswerPreserved: true, serverFeedbackVisible: true, noAutomaticAdvance: true, overflow }
}
