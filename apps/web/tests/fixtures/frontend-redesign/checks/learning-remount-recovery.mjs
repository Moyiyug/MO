import { installLearningFlows } from '../learningFlows.mjs'

export default async function learningRemountRecovery(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, notes, question } = await installLearningFlows(page)
  controls.progressWrite = controls.masteryWrite = 'lost'
  notes[0].meta.quiz.push({ ...question, id: 'next-question', question: '返回后继续的第二题' })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: 'Studio', exact: true }).click()
  const note = page.locator('.mo-nb-note-open:visible')
  const open = async index => page.getByRole('button', { name: notes[index].title, exact: false }).first().click()
  const back = async () => note.getByRole('button', { name: '返回 Studio', exact: true }).click()
  await open(0)
  await note.getByRole('radio').first().click()
  await note.getByRole('button', { name: '核对答题进度', exact: true }).click()
  await note.getByRole('button', { name: '保留本地答案并继续', exact: true }).click()
  await note.getByRole('button', { name: '核对掌握记录', exact: true }).click()
  await note.getByRole('button', { name: '按已读状态继续', exact: true }).click()
  await back()
  await open(0)
  await note.waitFor()
  const quizRestored = await note.locator('.mo-quiz-explain').count() > 0
  if (!quizRestored) {
    await note.getByRole('radio').first().click()
    await note.getByRole('button', { name: '核对答题进度', exact: true }).waitFor()
  } else {
    await note.getByRole('radio').nth(2).click()
    await note.locator('.mo-quiz-explain').nth(1).waitFor()
  }
  const quizWrites = state.writes.length
  await page.screenshot({ path: `${output}/quiz-remount-recovery-390.png`, animations: 'disabled', scale: 'css' })
  await back()
  await open(1)
  await note.getByRole('button', { name: '记住了', exact: true }).click()
  await note.getByRole('button', { name: '核对掌握记录', exact: true }).click()
  await note.getByRole('button', { name: '按已读状态继续', exact: true }).click()
  await back()
  await open(1)
  const remember = note.getByRole('button', { name: '记住了', exact: true })
  const glossaryProtected = await remember.isDisabled()
  if (!glossaryProtected) {
    await remember.click()
    await note.getByRole('button', { name: '核对掌握记录', exact: true }).waitFor()
  }
  const glossaryWrites = state.writes.length - quizWrites
  await page.screenshot({ path: `${output}/glossary-remount-recovery-390.png`, animations: 'disabled', scale: 'css' })
  if (!quizRestored || !glossaryProtected || quizWrites !== 2 || glossaryWrites !== 1) throw Error(`Learning remount dropped recovery: ${JSON.stringify({ quizRestored, glossaryProtected, quizWrites, glossaryWrites })}`)
  return { quizRestored, glossaryProtected, quizWrites, glossaryWrites, localPracticeContinuesWithoutReplay: true }
}
