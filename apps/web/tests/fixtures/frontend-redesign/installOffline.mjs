// Run through the existing Playwright tool with this function as its callback.
// Every backend request is fulfilled or rejected here. No backend is contacted.
export default async function installOffline(page, { baseURL = 'http://127.0.0.1:5174' } = {}) {
  const frontend = new URL(baseURL)
  if (frontend.protocol !== 'http:' || !['127.0.0.1', 'localhost'].includes(frontend.hostname)) throw new Error('Offline fixtures require a local frontend')
  const onlyFrontend = route => [frontend.origin, 'http://127.0.0.1:5174', 'http://127.0.0.1:5175'].includes(new URL(route.request().url()).origin)
    ? route.continue() : route.abort('blockedbyclient')
  await page.route('**/*', onlyFrontend)
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):8000\//, route => route.abort('blockedbyclient'))
  await page.goto(`${frontend.origin}/proposals`)
  const data = await page.evaluate(async () => (await import('/tests/fixtures/frontend-redesign/scenarios.mjs')).scenarios)
  await page.unrouteAll({ behavior: 'ignoreErrors' })
  await page.route('**/*', onlyFrontend)
  const writes = []
  const unmatched = []
  const controls = { approvalRead: 200, approvalDecision: 503, continueResult: 503, approvalItems: null, acceptedContinue: 0 }
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):8000\//, async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    const approvals = controls.approvalItems ?? (new URL(page.url()).pathname.startsWith('/repro/') ? [data.approval] : [])
    const json = (body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) {
      writes.push({ path, method: request.method(), body: request.postData() })
      const result = path.startsWith('/kernel/approvals/') ? controls.approvalDecision : path.endsWith('/continue') ? controls.continueResult : 503
      if (result === 'responseLost') {
        controls.acceptedContinue += 1
        data.run = { ...data.run, rounds: data.run.rounds + 1, status: 'running' }
        return route.abort('connectionreset')
      }
      if (result === 'timeout') return route.abort('timedout')
      if (result === 200 && path.endsWith('/continue')) {
        controls.acceptedContinue += 1
        data.run = { ...data.run, rounds: data.run.rounds + 1, status: 'running' }
        return json(data.run)
      }
      if (result === 200 && path.startsWith('/kernel/approvals/')) { controls.approvalItems = []; return json({ ok: true }) }
      if (result === 404 || result === 409) return json(data.errors[result === 404 ? 'missing' : 'conflict'].body, result)
      return json(data.errors.unavailable.body, 503)
    }
    if (path.endsWith('/events') || path.endsWith('/stream')) {
      if (path.startsWith('/kernel/approvals') && controls.approvalRead !== 200) return route.abort('failed')
      const event = path.startsWith('/kernel/approvals') ? `event: approvals\ndata: ${JSON.stringify({ items: approvals })}\n\n` : ': offline fixture\n\n'
      return route.fulfill({ status: 200, contentType: 'text/event-stream', body: event })
    }
    if (path === '/health') return json({ kernel: 'on' })
    if (path === '/kernel/approvals') return controls.approvalRead === 200 ? json({ items: approvals }) : json(data.errors.unavailable.body, controls.approvalRead)
    if (path === '/kernel/runs') return json({ items: [] })
    if (path === '/api/proposals') return json(data.proposals)
    if (path === `/api/proposals/by-project/${data.proposal.id}`) return json({ conversation_id: data.proposal.conversation_id })
    if (path === '/api/proposals/fx-proposal') return json(data.proposal)
    if (path === '/api/notebooks') return json({ items: [{ ...data.conversations['fx-notebook'], source_count: 1, note_count: 1, message_count: 2, task_titles: [] }], total: 1 })
    if (/^\/api\/notebooks\/(task-options|repo-options)$/.test(path)) return json([])
    const conversation = path.match(/^\/api\/conversations\/([^/]+)(\/messages)?$/)
    if (conversation) return data.conversations[conversation[1]] ? json(conversation[2] ? (data.messages[conversation[1]] ?? { items: [], next_cursor: null }) : data.conversations[conversation[1]]) : json(data.errors.missing.body, 404)
    const notebook = path.match(/^\/api\/notebooks\/[^/]+\/(.+)$/)
    if (notebook) {
      const resources = { sources: [data.source], 'deleted-sources': [], 'sources/source-1': data.sourceDetail, notes: [data.note], 'notes/note-1': data.note, settings: data.settings, guide: data.guide, mastery: [], guided: null, discover: { items: [] } }
      if (Object.hasOwn(resources, notebook[1])) return json(resources[notebook[1]])
    }
    if (path === '/api/memory') return json({ items: [], total: 0, next_cursor: null })
    if (path.endsWith('/memory-events')) return json({ compactions: [], memories: [] })
    if (path.includes('/memory')) return json({ items: [], total: 0 })
    if (path === '/repro/runs') return json({ items: data.history, workspace_root_configured: true })
    if (path === '/repro/runs/fx-run') return json(data.run)
    if (path === '/repro/runs/fx-blocked') return json(data.blockedRun)
    if (path === '/repro/runs/fx-historical') return json(data.historicalRun)
    if (path === '/api/tasks/fx-task') return json(data.task)
    if (path === '/api/tasks/fx-task/report/versions') return json([{ id: data.snapshot.id, version: 1, status: 'draft', created_at: data.snapshot.created_at }])
    if (path === '/api/tasks/fx-task/report/versions/1') return json(data.snapshot)
    if (path.endsWith('/evidence-index')) return json({ items: [], claims: [], evidence: [], sources: [], version: 1, snapshot_id: data.snapshot.id })
    if (path.endsWith('/report/quality')) return json({ id: 'quality-1', snapshot_id: data.snapshot.id, task_id: 'fx-task', deterministic_gate_passed: false, dimensions: [], aggregate_score: 0, blocking_issues: [], non_blocking_issues: [], evaluator_warnings: [], created_at: data.snapshot.created_at })
    if (path === '/api/settings/network') return json(data.network)
    unmatched.push(path)
    return json({ detail: '离线样本未配置此读取' }, 404)
  })
  // Kept in the browser tool's session for explicit assertions, never app state.
  page.__frontendAcceptance = { data, writes, unmatched, controls, baseURL: frontend.origin }
  await page.reload()
  await page.getByRole('button', { name: '开始开题', exact: true }).waitFor()
  return { fixtureIds: Object.keys(data), backendContact: false }
}
