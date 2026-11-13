import { installNotebookFlows } from '../notebookFlows.mjs'

export default async function notebookCreate(page, { output }) {
  const state = page.__frontendAcceptance
  const { controls, longTitle } = await installNotebookFlows(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent`)
  await page.locator('a[href="/agent/fx-notebook"]').first().waitFor()
  await page.getByRole('textbox', { name: '搜索笔记本', exact: true }).fill('保留搜索')
  controls.list = 503
  await page.getByRole('textbox', { name: '搜索笔记本', exact: true }).fill('失败搜索')
  await page.getByText('状态暂未同步', { exact: true }).waitFor()
  if (await page.getByText(/没有匹配.*失败搜索/).count()) throw Error('Failed search falsely presents no-match')
  if (await page.getByRole('textbox', { name: '搜索笔记本', exact: true }).inputValue() !== '失败搜索') throw Error('Read failure cleared search')
  await page.screenshot({ path: `${output}/notebook-list-error-390.png`, animations: 'disabled', scale: 'css' })
  controls.list = 200
  await page.goto(`${state.baseURL}/agent/new`)
  const input = page.getByRole('textbox', { name: '笔记本名称', exact: true })
  await input.waitFor()
  if (state.writes.length) throw Error('Opening creation page created a notebook automatically')
  await input.fill(longTitle)
  const before = state.writes.length
  await input.dispatchEvent('compositionstart')
  await input.dispatchEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 229, isComposing: true, bubbles: true })
  await input.dispatchEvent('compositionend')
  if (state.writes.length !== before) throw Error('Synthetic composition submitted notebook')
  await page.getByRole('button', { name: '创建笔记本', exact: true }).click()
  await page.getByRole('alert').first().waitFor()
  if (await input.inputValue() !== longTitle) throw Error('Create failure lost name')
  await page.screenshot({ path: `${output}/notebook-create-error-390.png`, animations: 'disabled', scale: 'css' })
  controls.create = 200
  await page.getByRole('button', { name: '创建笔记本', exact: true }).click()
  await page.waitForURL('**/agent/fx-created')
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '来源', exact: true }).click()
  await page.getByRole('button', { name: '添加来源', exact: true }).waitFor()
  const writes = state.writes.filter(write => write.path === '/api/conversations')
  if (writes.length !== 2 || writes.some(write => write.body.title !== longTitle) || state.writes.length !== 2) throw Error(`Unexpected creation writes ${JSON.stringify(state.writes)}`)
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  if (overflow > 1) throw Error(`Long notebook title overflows ${overflow}`)
  return { explicitCreateOnly: true, compositionSyntheticProtected: true, namePreservedOnFailure: true, correctCreatedRoute: true, noGenerationWrite: true, overflow }
}
