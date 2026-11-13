import { installNotebookFlows } from '../notebookFlows.mjs'

export default async function discoverSubmit(page, { output }) {
  const state = page.__frontendAcceptance
  const { candidates } = await installNotebookFlows(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '来源', exact: true }).click()
  await page.getByRole('button', { name: '发现来源', exact: true }).click()
  const dialog = page.getByRole('dialog')
  const choice = dialog.getByRole('checkbox', { name: `选择 ${candidates[1].title}`, exact: true })
  await choice.check()
  // Simulate another client importing this source without any focus/visibility event here.
  candidates[1].in_notebook = true
  await dialog.getByRole('button', { name: '加入 1 个来源', exact: true }).click()
  await choice.waitFor({ state: 'hidden' })
  if (state.writes.length) throw Error('The retained dialog submitted a source that was already imported elsewhere')
  await page.screenshot({ path: `${output}/discover-submit-recheck-390.png`, animations: 'disabled', scale: 'css' })
  return { submittingRechecksCurrentMembership: true, noDuplicateImport: true, writes: 0 }
}
