import { installLearningFlows } from '../learningFlows.mjs'

export default async function learningPendingReentry(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, notes, question } = await installLearningFlows(page)
  notes[0].meta.quiz.push({ ...question, id: 'pending-next', question: '等待结束后继续的第二题' })
  controls.progressWrite = controls.masteryWrite = 'delayedLost'
  await page.setViewportSize({ width: 390, height: 844 })
  const results = []
  for (const index of [0, 1]) {
    controls.releaseProgress = controls.releaseMastery = null
    const writesBefore = state.writes.length
    await page.goto(`${state.baseURL}/agent/fx-notebook`)
    await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: 'Studio', exact: true }).click()
    const open = async () => page.getByRole('button', { name: notes[index].title, exact: false }).first().click()
    await open()
    const note = page.locator('.mo-nb-note-open:visible')
    if (index === 0) await note.getByRole('radio').first().click()
    else await note.getByRole('button', { name: '记住了', exact: true }).click()
    await note.getByRole('button', { name: '返回 Studio', exact: true }).click()
    await open()
    const protectedWhilePending = index === 0
      ? await note.getByRole('radio').nth(2).isDisabled() && await note.locator('.mo-quiz-explain').count() === 1
      : await note.getByRole('button', { name: '记住了', exact: true }).isDisabled()
    if (!controls.releaseMastery || (index === 0 && !controls.releaseProgress)) throw Error('Expected delayed learning request was not captured')
    controls.releaseProgress?.()
    controls.releaseMastery()
    if (protectedWhilePending) {
      if (index === 0) {
        await note.getByRole('button', { name: '核对答题进度', exact: true }).click()
        await note.getByRole('button', { name: '保留本地答案并继续', exact: true }).click()
      }
      await note.getByRole('button', { name: '核对掌握记录', exact: true }).click()
      await note.getByRole('button', { name: '按已读状态继续', exact: true }).click()
      if (index === 0 && await note.locator('.mo-quiz-explain').count() !== 1) throw Error('Pending quiz reentry lost its answer')
      if (index === 1 && !await note.getByRole('button', { name: '记住了', exact: true }).isDisabled()) throw Error('Pending glossary reentry lost its uncertainty guard')
    }
    results.push({ kind: index === 0 ? 'quiz' : 'glossary', protectedWhilePending, writes: state.writes.length - writesBefore })
    await page.screenshot({ path: `${output}/learning-pending-${index}-390.png`, animations: 'disabled', scale: 'css' })
  }
  if (results.some((result, index) => !result.protectedWhilePending || result.writes !== (index === 0 ? 2 : 1))) throw Error(`Pending learning reentry lost its owner: ${JSON.stringify(results)}`)
  return { results, lateFailureStillRecoverable: true, noNavigationReplay: true }
}
