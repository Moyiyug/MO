import { readFile } from 'node:fs/promises'

export default async function studioOperations(page, { output }) {
  const state = page.__frontendAcceptance
  const generated = { ...state.data.note, id: 'studio-pending', title: '离线学习指南', content: '', origin: 'studio', kind: 'study_guide', status: 'generating', meta: { stage: 'collecting' } }
  const failed = { ...state.data.note, id: 'studio-failed', title: '离线生成失败的原理说明', content: '', origin: 'studio', kind: 'principles', status: 'failed', meta: { error: '合成失败样本' } }
  let notes = [state.data.note, failed], releaseGeneration, deleteStatus = 503
  const sources = [state.data.source]
  const gate = new Promise(resolve => { releaseGeneration = resolve })
  const record = route => { const request = route.request(); state.writes.push({ path: new URL(request.url()).pathname, method: request.method(), body: request.postData() }) }
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  await page.route('**/api/notebooks/fx-notebook/notes', route => json(route, notes))
  await page.route('**/api/notebooks/fx-notebook/sources', route => json(route, sources))
  await page.route('**/api/notebooks/fx-notebook/sources/from-note-1', route => json(route, { ...sources.find(source => source.id === 'from-note-1'), chunks: [] }))
  await page.route('**/api/notebooks/fx-notebook/studio', async route => { record(route); await gate; notes.push(generated); return json(route, generated, 202) })
  await page.route('**/api/notebooks/fx-notebook/notes/studio-pending', route => {
    record(route)
    if (deleteStatus !== 204) return json(route, state.data.errors.unavailable.body, deleteStatus)
    notes = notes.filter(note => note.id !== generated.id)
    return route.fulfill({ status: 204, body: '' })
  })
  await page.route('**/api/notebooks/fx-notebook/notes/note-1/export?format=md', route => { record(route); return route.fulfill({ contentType: 'text/markdown', body: '# 离线笔记导出\n\n合成内容，仅用于界面验收。' }) })
  await page.route('**/api/notebooks/fx-notebook/notes/note-1/to-source', route => {
    record(route)
    const source = { ...state.data.source, id: 'from-note-1', ref: 'S2', ordinal: 2, kind: 'text', title: state.data.note.title }
    sources.push(source)
    return json(route, source, 201)
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const studio = page.getByRole('region', { name: 'Studio', exact: true })
  await studio.getByRole('button', { name: '生成学习指南', exact: true }).click()
  await studio.getByRole('button', { name: '收起 Studio', exact: true }).click()
  const rail = page.getByRole('navigation', { name: 'Studio（已收起）', exact: true })
  if (!await rail.getByRole('button', { name: '生成学习指南', exact: true }).isDisabled()) throw Error('Collapsed rail lost pending generation state')
  await rail.getByRole('button', { name: '展开 Studio', exact: true }).click()
  if (!await studio.getByRole('button', { name: '生成学习指南', exact: true }).isDisabled()) throw Error('Expanded Studio permits duplicate generation')
  if (state.writes.length !== 1) throw Error('Panel transition repeated generation')
  const accepted = page.waitForResponse(response => response.url().endsWith('/studio') && response.status() === 202)
  releaseGeneration()
  await accepted
  await studio.getByRole('button', { name: '停止生成学习指南', exact: true }).click()
  await studio.getByRole('alert').first().waitFor()
  if (!await studio.getByRole('button', { name: '停止生成学习指南', exact: true }).isVisible()) throw Error('Failed cancel hid running note')
  deleteStatus = 204
  await studio.getByRole('button', { name: '停止生成学习指南', exact: true }).click()
  await studio.getByRole('button', { name: '停止生成学习指南', exact: true }).waitFor({ state: 'hidden' })
  await studio.getByRole('button', { name: failed.title, exact: false }).first().click()
  await page.getByText('生成失败', { exact: true }).first().waitFor()
  await page.screenshot({ path: `${output}/studio-generation-failed-1440.png`, animations: 'disabled', scale: 'css' })
  await page.getByRole('button', { name: '返回 Studio', exact: true }).click()
  await studio.getByRole('button', { name: state.data.note.title, exact: false }).first().click()
  const note = page.locator('.mo-nb-note-open')
  await note.getByRole('button', { name: '导出', exact: true }).click()
  const downloaded = page.waitForEvent('download')
  await page.getByRole('menuitem', { name: 'Markdown（.md）', exact: true }).click()
  const download = await downloaded
  const content = await readFile(await download.path(), 'utf8')
  if (content !== '# 离线笔记导出\n\n合成内容，仅用于界面验收。' || download.suggestedFilename() !== `${state.data.note.title}.md`) throw Error('Export content or filename target mismatch')
  await note.getByRole('button', { name: '转为来源', exact: true }).click()
  await note.getByRole('button', { name: '已转为来源', exact: true }).waitFor()
  const paths = state.writes.map(write => write.path)
  if (paths.length !== 5 || paths.filter(path => path.endsWith('/studio')).length !== 1 || paths.filter(path => path.endsWith('/notes/studio-pending')).length !== 2 || !paths.includes('/api/notebooks/fx-notebook/notes/note-1/to-source')) throw Error(`Unexpected operation targets: ${JSON.stringify(paths)}`)
  return { sharedGenerationAcrossPanels: true, cancelFailureRetainsRunning: true, cancelConfirmed: true, failedNoteVisible: true, correctNoteExport: true, correctNoteToSource: true, paths }
}
