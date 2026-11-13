import { installLearningFlows } from '../learningFlows.mjs'

export default async function glossaryGuidedReview(page, { output }) {
  const state = page.__frontendAcceptance
  const { notes, glossary, guided } = await installLearningFlows(page)
  notes[1].meta.glossary = [
    { ...glossary, id: 'weak', term: '薄弱概念' },
    { ...glossary, id: 'known', term: '已掌握概念' },
  ]
  await page.route('**/api/notebooks/fx-notebook/mastery', route => {
    if (route.request().method() !== 'GET') return route.fallback()
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify([
      { concept_key: '薄弱概念', status: 'review', attempts: 1, score: 0, last_source: 'flashcard', last_note_id: notes[1].id },
      { concept_key: '已掌握概念', status: 'mastered', attempts: 1, score: 1, last_source: 'flashcard', last_note_id: notes[1].id },
    ]) })
  })
  guided.session = { ...guided.session, phase: 'done', status: 'completed', summary: {
    mastered: [], skipped: [], total: 1, review_cards: 1,
    weak: [{ concept: '薄弱概念', title: '薄弱概念', anchors: [], attempts: 1, takeaway: '需要再次复习', misconceptions: [] }],
  } }
  state.data.settings.guided = true
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const panels = page.getByRole('group', { name: '工作区面板' })
  await panels.getByRole('button', { name: 'Studio', exact: true }).click()
  await page.getByRole('button', { name: notes[1].title, exact: false }).first().click()
  const note = page.locator('.mo-nb-note-open:visible')
  await note.getByRole('button', { name: /^第 2 张/ }).click()
  await note.getByRole('button', { name: '翻面看解释', exact: true }).click()
  await note.getByRole('button', { name: '返回 Studio', exact: true }).click()
  await panels.getByRole('button', { name: '引导学习', exact: true }).click()
  await page.getByRole('button', { name: /^用记忆卡片复习/ }).click()
  await note.getByText('复习模式', { exact: true }).waitFor()
  if (await note.getByText('这一轮看完了', { exact: true }).isVisible().catch(() => false)) throw Error('New one-card review inherited old index and falsely showed completion')
  await note.getByRole('region', { name: '正面', exact: true }).getByText('薄弱概念', { exact: true }).waitFor()
  if (await note.getByTestId('flashcard').getAttribute('class').then(value => value.includes('is-flipped'))) throw Error('New review inherited old flipped state')
  if (await note.getByRole('button', { name: /^第 / }).count() !== 1 || state.writes.length) throw Error('Review did not select exactly the weak card or caused a mutation')
  await page.screenshot({ path: `${output}/glossary-guided-review-390.png`, animations: 'disabled', scale: 'css' })
  return { firstWeakCardVisible: true, newReviewStartsFront: true, weakCards: 1, writes: 0 }
}
