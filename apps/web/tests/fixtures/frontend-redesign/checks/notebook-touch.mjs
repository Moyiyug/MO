import { installNotebookFlows } from '../notebookFlows.mjs'
import { inspectTouchTargets } from '../touchGeometry.mjs'

export default async function notebookTouch(page, { output }) {
  const state = page.__frontendAcceptance
  await installNotebookFlows(page)
  if (!await page.evaluate(() => matchMedia('(pointer: coarse)').matches)) throw Error('Run notebook-touch with --touch')
  const results = []
  const issues = []
  async function inspect(name, scope) {
    const { targets, failures } = await inspectTouchTargets(page, scope)
    if (failures.length) issues.push({ name, failures })
    results.push({ name, targets })
    await page.screenshot({ path: `${output}/notebook-touch-${name}.png`, animations: 'disabled', scale: 'css' })
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/new`)
  await page.getByRole('textbox', { name: '笔记本名称', exact: true }).waitFor()
  await inspect('create', page.locator('.m3-notebook-create'))
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const panels = page.getByRole('group', { name: '工作区面板' })
  await panels.getByRole('button', { name: '来源', exact: true }).click()
  await inspect('sources', page.getByRole('region', { name: '来源', exact: true }))
  await page.getByRole('button', { name: '添加来源', exact: true }).click()
  await inspect('source-types', page.getByRole('dialog'))
  await page.getByRole('dialog').getByRole('button', { name: /^粘贴文本/ }).click()
  await inspect('source-text', page.getByRole('dialog'))
  await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).last().click()
  await page.getByRole('button', { name: '发现来源', exact: true }).click()
  await page.getByRole('dialog').getByText('已经加入的离线论文', { exact: true }).waitFor()
  await inspect('discover', page.getByRole('dialog'))
  await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).last().click()
  await panels.getByRole('button', { name: 'Studio', exact: true }).click()
  await inspect('studio', page.getByRole('region', { name: 'Studio', exact: true }))
  await page.getByRole('button', { name: state.data.note.title, exact: false }).first().click()
  const note = page.locator('.mo-nb-note-open')
  await note.getByRole('button', { name: '更多操作', exact: true }).click()
  await page.getByRole('menuitem', { name: '编辑内容', exact: true }).click()
  await inspect('note', note)
  if (state.writes.length) throw Error('Touch inspection started unexpected mutations')
  if (issues.length) throw Error(`Small/unreachable touch targets: ${JSON.stringify(issues)}`)
  return { coarsePointerEmulation: true, results, noWrites: true }
}
