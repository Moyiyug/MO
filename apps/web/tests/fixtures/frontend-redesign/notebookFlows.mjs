// Synthetic notebook workflows for browser acceptance. All mutations stay inside Page routes.
export async function installNotebookFlows(page) {
  const state = page.__frontendAcceptance
  const controls = { create: 503, list: 200, rename: 503, noteSave: 503, addSource: 503, discoverRead: 200, batchCount: 0, releaseNote: null }
  const longTitle = '用于验证长标题可读性和按钮可达性的离线研究笔记本'.repeat(4)
  const candidates = [
    { kind: 'paper', key: 'paper-existing', title: '已经加入的离线论文', add_ref: 'fixture:paper-existing', in_notebook: true, score: 1, url: null },
    { kind: 'paper', key: 'paper-first', title: '第一份离线论文：检索系统的评价边界与数据规模'.repeat(3), add_ref: 'fixture:paper-first', score: 0.9, url: null, reason: '说明为何固定同一数据划分，再比较检索质量与性能。'.repeat(8) },
    { kind: 'repo', key: 'repo-second', title: 'second_repository_with_a_very_long_unbroken_identifier_for_layout_checks', add_ref: 'fixture:repo-second', score: 0.8, url: null, description: '离线仓库候选，用于部分失败恢复检查。', reason: '代码提供可以阅读的验证入口。'.repeat(8) },
  ]
  const run = { id: 'discover-flow', goal: '理解检索系统的评价边界', status: 'done', created_at: '2026-11-13T00:00:00Z', papers: candidates.filter(x => x.kind === 'paper'), repos: candidates.filter(x => x.kind === 'repo'), notes: [] }
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  const record = route => {
    const request = route.request()
    const body = request.postData() ? request.postDataJSON() : null
    state.writes.push({ path: new URL(request.url()).pathname, method: request.method(), body })
    return body
  }
  await page.route('**/api/notebooks?*', route => json(route, controls.list === 200 ? { items: [{ ...state.data.conversations['fx-notebook'], title: longTitle, source_count: 1, note_count: 1, message_count: 2, task_titles: [] }], total: 1 } : state.data.errors.unavailable.body, controls.list))
  await page.route('**/api/conversations', async route => {
    if (route.request().method() !== 'POST') return route.fallback()
    const body = record(route)
    if (controls.create !== 200) return json(route, state.data.errors.unavailable.body, controls.create)
    const created = { ...state.data.conversations['fx-notebook'], id: 'fx-created', title: body.title, last_message_seq: 0 }
    state.data.conversations['fx-created'] = created
    state.data.messages['fx-created'] = { items: [], next_cursor: null }
    return json(route, created, 201)
  })
  await page.route('**/api/notebooks/fx-created/**', route => {
    const tail = new URL(route.request().url()).pathname.split('/fx-created/')[1]
    const resources = { sources: [], 'deleted-sources': [], notes: [], settings: state.data.settings, guide: { ...state.data.guide, source_count: 0, enabled_count: 0 }, mastery: [], guided: null }
    return Object.hasOwn(resources, tail) ? json(route, resources[tail]) : route.fallback()
  })
  await page.route('**/api/notebooks/fx-notebook', route => {
    if (route.request().method() !== 'PATCH') return route.fallback()
    const body = record(route)
    if (controls.rename !== 200) return json(route, state.data.errors.unavailable.body, controls.rename)
    state.data.conversations['fx-notebook'].title = body.title
    return route.fulfill({ status: 204, body: '' })
  })
  await page.route('**/api/notebooks/fx-notebook/notes/note-1', async route => {
    if (route.request().method() !== 'PATCH') return route.fallback()
    const body = record(route)
    if (controls.noteSave === 'delayed') await new Promise(resolve => { controls.releaseNote = resolve })
    else if (controls.noteSave !== 200) return json(route, state.data.errors.unavailable.body, controls.noteSave)
    state.data.note = { ...state.data.note, ...body }
    return json(route, state.data.note)
  })
  await page.route('**/api/notebooks/fx-notebook/sources', route => {
    if (route.request().method() !== 'POST') return route.fallback()
    const body = record(route)
    return json(route, controls.addSource === 200 ? { ...state.data.source, id: 'added-source', title: body.title ?? '离线新增文本' } : state.data.errors.unavailable.body, controls.addSource === 200 ? 201 : controls.addSource)
  })
  await page.route('**/api/notebooks/fx-notebook/discover/latest', route => json(route, controls.discoverRead === 200 ? run : state.data.errors.unavailable.body, controls.discoverRead))
  await page.route('**/api/notebooks/fx-notebook/sources/batch', route => {
    const body = record(route)
    controls.batchCount += 1
    const results = body.items.map(item => {
      const ok = item.ref === 'fixture:paper-first' || controls.batchCount > 1
      if (ok) candidates.find(candidate => candidate.add_ref === item.ref).in_notebook = true
      return { ref: item.ref, ok, ...(ok ? { source: { ...state.data.source, id: item.ref } } : { error: 'NETWORK_UNAVAILABLE', detail: '离线网络暂时不可用' }) }
    })
    return json(route, { added: results.filter(item => item.ok).length, results })
  })
  return { controls, longTitle, candidates, run }
}
