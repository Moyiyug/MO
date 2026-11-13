import { installNotebookFlows } from '../notebookFlows.mjs'

export default async function studioDrafts(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls } = await installNotebookFlows(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const tabs = page.getByRole('group', { name: '工作区面板' })
  await tabs.getByRole('button', { name: 'Studio', exact: true }).click()
  await page.getByRole('button', { name: state.data.note.title, exact: false }).first().click()
  const note = page.locator('.mo-nb-note-open')
  await note.getByRole('button', { name: '更多操作', exact: true }).click()
  await page.getByRole('menuitem', { name: '编辑内容', exact: true }).click()
  const editor = note.getByRole('textbox', { name: '笔记内容', exact: true })
  const draft = '尚未保存的中文笔记\n需要在切换和失败之后保留。'
  await editor.fill(draft)
  await note.getByRole('button', { name: '保存', exact: true }).click()
  await note.getByRole('alert').first().waitFor()
  if (await editor.inputValue() !== draft) throw Error('Failed note save lost draft')
  await tabs.getByRole('button', { name: '对话', exact: true }).click()
  await tabs.getByRole('button', { name: 'Studio', exact: true }).click()
  if (await editor.inputValue() !== draft) throw Error('Panel switch lost note draft')
  // Closing the editor must preserve the draft or ask before discarding; exercise the preserved path.
  await note.getByRole('button', { name: '返回 Studio', exact: true }).click()
  if (await page.getByRole('dialog').count()) {
    await page.getByRole('dialog').getByRole('button', { name: /继续编辑|取消/ }).first().click()
  } else {
    await page.getByRole('button', { name: state.data.note.title, exact: false }).first().click()
  }
  if (await editor.inputValue() !== draft) throw Error('Returning to Studio discarded unsaved note')
  controls.noteSave = 'delayed'
  const saving = page.waitForRequest(request => request.method() === 'PATCH' && request.url().endsWith('/notes/note-1'))
  await note.getByRole('button', { name: '保存', exact: true }).click()
  await saving
  const later = `${draft}\n保存请求之后继续写入的新内容。`
  await editor.fill(later)
  if (!controls.releaseNote) throw Error('No pending note response')
  const saved = page.waitForResponse(response => response.url().endsWith('/notes/note-1') && response.request().method() === 'PATCH')
  controls.releaseNote()
  await saved
  await note.getByText('未保存的修改', { exact: true }).waitFor()
  if (await editor.inputValue() !== later) throw Error('Late save response cleared newer note edits')
  await page.screenshot({ path: `${output}/studio-late-save-390.png`, animations: 'disabled', scale: 'css' })
  const writes = state.writes.filter(write => write.path.endsWith('/notes/note-1'))
  if (writes.length !== 2 || state.writes.length !== 2) throw Error('Unexpected note operation or duplicate write')
  return { failedDraftPreserved: true, panelSwitchPreserved: true, backProtected: true, lateSuccessPreservedNewerText: true, onlyTwoExplicitWrites: true }
}
