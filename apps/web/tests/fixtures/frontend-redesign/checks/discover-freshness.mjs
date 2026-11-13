import { installNotebookFlows } from '../notebookFlows.mjs'

export default async function discoverFreshness(page, { output }) {
  const state = page.__frontendAcceptance
  const { run, candidates } = await installNotebookFlows(page)
  let status = 200, releaseRead
  await page.route('**/api/notebooks/fx-notebook/discover/latest', async route => {
    if (status === 'delayed') await new Promise(resolve => { releaseRead = resolve })
    return route.fulfill({ status: status === 503 ? 503 : 200, contentType: 'application/json', body: JSON.stringify(status === 503 ? state.data.errors.unavailable.body : run) })
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '来源', exact: true }).click()
  const open = page.getByRole('button', { name: '发现来源', exact: true })
  await open.click()
  const dialog = page.getByRole('dialog')
  const choice = () => dialog.getByRole('checkbox', { name: `选择 ${candidates[1].title}`, exact: true })
  await choice().check()
  // A browser visibility event starts the normal query revalidation; no private cache hooks.
  // The application intentionally considers query data fresh for five seconds.
  await page.waitForTimeout(5100)
  status = 503
  const failed = page.waitForResponse(response => response.url().endsWith('/discover/latest') && response.status() === 503)
  await page.evaluate(() => window.dispatchEvent(new Event('visibilitychange')))
  await failed
  await dialog.getByRole('button', { name: '重试读取', exact: true }).waitFor()
  if (!await choice().isChecked()) throw Error('Discovery refresh failure discarded the local selection')
  const add = dialog.getByRole('button', { name: '加入 1 个来源', exact: true })
  if (!await add.isDisabled()) throw Error('Discovery allows imports based on a failed latest-state refresh')
  status = 'delayed'
  await dialog.getByRole('button', { name: '重试读取', exact: true }).click()
  if (!await add.isDisabled()) throw Error('Discovery allows imports while checking whether candidates are already present')
  candidates[1].in_notebook = true
  status = 200
  releaseRead()
  await choice().waitFor({ state: 'hidden' })
  if (state.writes.length) throw Error('Revalidation unexpectedly imported a source')
  await page.screenshot({ path: `${output}/discover-revalidated-390.png`, animations: 'disabled', scale: 'css' })
  return { failedReadRetainsSelection: true, staleAndPendingCannotAdd: true, confirmedExistingNotSelectable: true, writes: 0 }
}
