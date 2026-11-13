export default async function sourcesBatch(page, { output }) {
  const state = page.__frontendAcceptance
  const sources = ['失败后保持原选择', '成功后保留新选择'].map((title, index) => ({ ...state.data.source, id: `batch-source-${index}`, ref: `S${index + 1}`, ordinal: index + 1, kind: 'text', title, enabled: false }))
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  let releaseSuccess
  const gate = new Promise(resolve => { releaseSuccess = resolve })
  await page.route('**/api/notebooks/fx-notebook/sources', route => json(route, sources))
  await page.route('**/api/notebooks/fx-notebook/sources/batch-source-*', async route => {
    const request = route.request()
    const id = new URL(request.url()).pathname.split('/').pop()
    if (request.method() === 'GET') return json(route, { ...sources.find(source => source.id === id), summary: '离线批量选择样本', chunks: [] })
    state.writes.push({ path: new URL(request.url()).pathname, method: request.method(), body: request.postDataJSON() })
    if (id === sources[0].id) return json(route, state.data.errors.unavailable.body, 503)
    await gate
    sources[1].enabled = true
    return json(route, sources[1])
  })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(`${state.baseURL}/agent/fx-notebook`)
  await page.getByRole('group', { name: '工作区面板' }).getByRole('button', { name: '来源', exact: true }).click()
  const panel = page.getByRole('region', { name: '来源', exact: true })
  const failed = page.waitForResponse(response => response.url().endsWith('/sources/batch-source-0') && response.status() === 503)
  // Inclusion changes are confirmed per source; the whole checkbox need not turn on immediately.
  await panel.getByRole('checkbox', { name: '全选来源', exact: true }).click()
  await failed
  if (!await panel.getByRole('checkbox', { name: '全选来源', exact: true }).isDisabled()) throw Error('Batch unlocks while another source is still pending')
  for (const source of sources) {
    if (!await panel.getByRole('checkbox', { name: `在对话中使用 ${source.title}`, exact: true }).isDisabled()) throw Error('An item can race against its batch operation')
  }
  releaseSuccess()
  await page.waitForFunction(() => document.querySelector('input[aria-label="全选来源"]')?.disabled === false)
  await panel.getByRole('alert').filter({ hasText: /未能|失败/ }).first().waitFor()
  const final = []
  for (const source of sources) final.push(await panel.getByRole('checkbox', { name: `在对话中使用 ${source.title}`, exact: true }).isChecked())
  if (final[0] !== false || final[1] !== true) throw Error(`One failure rolled back an unrelated success: ${JSON.stringify(final)}`)
  if (state.writes.length !== 2) throw Error('Batch repeated a write')
  await page.screenshot({ path: `${output}/sources-batch-partial-390.png`, animations: 'disabled', scale: 'css' })
  return { pendingCoversWholeBatch: true, conflictingInputsDisabled: true, failureRemainsAfterLaterSuccess: true, finalSelection: final }
}
