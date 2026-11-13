export default async function studioRecovery(page, { output }) {
  const state = page.__frontendAcceptance
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  const record = route => state.writes.push({ path: new URL(route.request().url()).pathname, method: route.request().method(), body: route.request().postDataJSON() })
  let notesStatus = 'delayed', releaseNotes, started = 0, converted = 0
  const gate = new Promise(resolve => { releaseNotes = resolve })
  await page.route('**/api/notebooks/fx-notebook/notes', async route => {
    if (notesStatus === 'delayed') await gate
    return json(route, notesStatus === 503 ? state.data.errors.unavailable.body : [state.data.note], notesStatus === 503 ? 503 : 200)
  })
  await page.route('**/api/notebooks/fx-notebook/studio', route => { record(route); started += 1; return json(route, state.data.errors.unavailable.body, 503) })
  await page.route('**/api/notebooks/fx-notebook/notes/note-1/to-source', route => { record(route); converted += 1; return route.abort('connectionreset') })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: 'Studio', exact: true }).click()
  const studio = page.getByRole('region', { name: 'Studio', exact: true })
  const generate = studio.getByRole('button', { name: '生成学习指南', exact: true })
  await generate.waitFor()
  if (!await generate.isDisabled()) throw Error('Studio allows a new run before its current notes have loaded')
  notesStatus = 200
  releaseNotes()
  await page.waitForFunction(() => !document.querySelector('button[aria-label="生成学习指南"]').disabled)
  await studio.getByRole('button', { name: '定制学习指南', exact: true }).click()
  const focus = page.getByRole('textbox', { name: '学习材料重点', exact: true })
  const draft = '保留自定义学习重点：比较检索质量与运行时间。'
  await focus.fill(draft)
  await page.getByRole('combobox').selectOption('experiment')
  await studio.getByRole('button', { name: '生成', exact: true }).click()
  await studio.getByRole('alert').first().waitFor()
  if (!await focus.isVisible() || await focus.inputValue() !== draft) throw Error('A failed customized generation hid or discarded the submitted draft')
  await studio.getByRole('button', { name: state.data.note.title, exact: false }).first().click()
  await page.getByRole('button', { name: '返回 Studio', exact: true }).click()
  if (!await focus.isVisible()) await studio.getByRole('button', { name: '定制学习指南', exact: true }).click()
  if (await focus.inputValue() !== draft || await page.getByRole('combobox').inputValue() !== 'experiment') throw Error('Opening a note erased the custom generation draft')
  await page.screenshot({ path: `${output}/studio-custom-recovery-390.png`, animations: 'disabled', scale: 'css' })
  await studio.getByRole('button', { name: state.data.note.title, exact: false }).first().click()
  const note = page.locator('.mo-nb-note-open')
  await note.getByRole('button', { name: '转为来源', exact: true }).click()
  await note.getByText(/暂时无法确认|结果待核对/).first().waitFor()
  const retry = note.getByRole('button', { name: '转为来源', exact: true })
  if (await retry.count() && !await retry.isDisabled()) throw Error('Lost note-to-source response allows immediate duplicate creation')
  await page.getByRole('button', { name: '返回 Studio', exact: true }).click()
  await studio.getByRole('button', { name: state.data.note.title, exact: false }).first().click()
  await note.getByText(/暂时无法确认|结果待核对/).first().waitFor()
  if (await retry.count() && !await retry.isDisabled()) throw Error('Reopening the note lost its unresolved conversion guard')
  if (started !== 1 || converted !== 1) throw Error('Panel switching repeated a write')
  await page.screenshot({ path: `${output}/studio-conversion-unknown-390.png`, animations: 'disabled', scale: 'css' })
  return { initialReadBlocksGeneration: true, customFailureKeepsDraft: true, noteRoundtripKeepsDraft: true, conversionUnknownSurvivesRoundtrip: true, started, converted }
}
