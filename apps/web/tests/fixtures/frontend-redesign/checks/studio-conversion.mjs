export default async function studioConversion(page, { output }) {
  const state = page.__frontendAcceptance
  let sources = [state.data.source], conversions = 0
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  const record = route => state.writes.push({ path: new URL(route.request().url()).pathname, method: route.request().method() })
  await page.route('**/api/notebooks/fx-notebook/sources', route => json(route, sources))
  await page.route('**/api/notebooks/fx-notebook/sources/converted-note-*', route => {
    const id = new URL(route.request().url()).pathname.split('/').pop()
    if (route.request().method() === 'GET') return json(route, { ...sources.find(source => source.id === id), chunks: [] })
    record(route)
    sources = sources.filter(source => source.id !== id)
    return route.fulfill({ status: 204, body: '' })
  })
  await page.route('**/api/notebooks/fx-notebook/notes/note-1/to-source', route => {
    record(route)
    conversions += 1
    const source = { ...state.data.source, id: `converted-note-${conversions}`, ref: `S${conversions + 1}`, ordinal: conversions + 1, kind: 'text', title: '已确认转换的离线笔记' }
    sources.push(source)
    return json(route, source, 201)
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  const panels = page.getByRole('group', { name: '工作区面板' })
  await panels.getByRole('button', { name: 'Studio', exact: true }).click()
  const open = () => page.getByRole('region', { name: 'Studio', exact: true }).getByRole('button', { name: state.data.note.title, exact: false }).first().click()
  await open()
  const note = page.locator('.mo-nb-note-open')
  await note.getByRole('button', { name: '转为来源', exact: true }).click()
  await note.getByRole('button', { name: '已转为来源', exact: true }).waitFor()
  await note.getByRole('button', { name: '返回 Studio', exact: true }).click()
  await open()
  if (!await note.getByRole('button', { name: '已转为来源', exact: true }).isDisabled()) throw Error('Confirmed conversion allows immediate duplicate despite existing source')
  await note.getByRole('button', { name: '返回 Studio', exact: true }).click()
  await panels.getByRole('button', { name: '来源', exact: true }).click()
  await page.getByRole('button', { name: '更多操作 已确认转换的离线笔记', exact: true }).click()
  await page.getByRole('menuitem', { name: '删除来源', exact: true }).click()
  await page.getByRole('button', { name: '删除', exact: true }).click()
  await page.locator('.mo-nb-source-title').filter({ hasText: '已确认转换的离线笔记' }).waitFor({ state: 'hidden' })
  await panels.getByRole('button', { name: 'Studio', exact: true }).click()
  await open()
  await note.getByRole('button', { name: '转为来源', exact: true }).click()
  await note.getByRole('button', { name: '已转为来源', exact: true }).waitFor()
  if (conversions !== 2 || state.writes.length !== 3) throw Error(`Wrong conversion/delete count: ${JSON.stringify(state.writes)}`)
  await page.screenshot({ path: `${output}/studio-convert-after-removal-390.png`, animations: 'disabled', scale: 'css' })
  return { confirmedExistingConversionGuarded: true, confirmedRemovalAllowsNewConversion: true, conversions, writes: 3 }
}
