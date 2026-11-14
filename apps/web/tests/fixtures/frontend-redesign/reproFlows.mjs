// Synthetic Repro API scenarios. Every action is intercepted; no repository is
// downloaded, no command is executed, and no real backend is contacted.
export async function installReproFlows(page) {
  const state = page.__frontendAcceptance
  const started = 1794528000
  const design = { schema_version: 1, objective: '在固定候选范围比较检索准确率', total_samples: 1000, held_out_samples: 100, disjoint_query_base: true, planned_base_sizes: [500], evaluation_goal: 'same_corpus_accuracy', candidate_scope: '固定 500 条样本', truth_scope: '同一候选集合', returned_k: 10, truth_k: 10, varied_factors: ['检索实现'], claimed_single_factor: true, evidence_refs: {} }
  const target = { kind: 'test_suite', description: '离线验收样本：固定数据检索测试', source_ref: 'README.md#validation', source_files: ['README.md'], argv: ['python', '-m', 'pytest', 'tests/test_search.py'], cwd: '.', expected_exit_code: 0, metrics: [{ name: 'recall', value: 90, tolerance: 1, unit: 'percent' }] }
  const plan = { version: 1, hash: 'fixture-plan-v1', source_id: 'fixture-source', source_manifest_hash: 'fixture-manifest', source_commit: 'abcdef1234567890', target, authorization: { model_cost_limit_usd_per_round: 1, network: '按需审批', scope: '仅限本次工作区' }, environment: { os: { system: 'Windows', arch: 'AMD64' }, python: { executable: 'python', version: '3.13' }, dependencies: { gpu_support: 'cpu_supported', resolution_status: 'consistent' } }, blockers: [], limitations: ['只覆盖本次指定的测试目标'], experiment_design: design, experiment_review: { schema_version: 1, design_hash: 'fixture-design', source_binding: 'fixture-manifest', status: 'conditionally_consistent', issues: [], checked_fields: ['total_samples', 'planned_base_sizes'], unconfirmed_fields: [] } }
  const capabilities = { preparing: ['cancel'], pending: ['cancel'], awaiting_approval: ['approve_plan', 'revise_design', 'cancel'], approved: ['execute', 'revise_design', 'cancel'], running: ['cancel'], needs_user: ['answer', 'cancel'], blocked: ['revise_design', 'continue'], failed: ['revise_design', 'continue'], done: ['revise_design', 'continue'], cancelled: ['revise_design'], interrupted: ['recover'], stale: [] }
  const run = (id, status = 'awaiting_approval', extra = {}) => ({ ...structuredClone(state.data.run), id, title: `离线复现 ${id}`, status, repo_url: 'https://example.invalid/research/search', started, attempt: 1, stage: status === 'done' ? 'report' : 'plan', stage_zh: status === 'done' ? '结果与证据' : '准备计划', steps: [], timeline: [], session_id: null, plan: structuredClone(plan), allowed_actions: capabilities[status] ?? [], required_inputs: [], ...extra })
  const runs = Object.fromEntries(Object.keys(capabilities).map(status => [`s4-${status}`, run(`s4-${status}`, status)]))
  runs['s4-blocked'].plan.blockers = ['计划规模超过可用数据，请修正实验设计。']
  runs['s4-blocked'].plan.experiment_review = { ...plan.experiment_review, status: 'blocked', issues: [{ code: 'SAMPLE_CAPACITY_EXCEEDED', field: 'planned_base_sizes', severity: 'block', message: '计划规模超过可用数据，请修正实验设计。' }] }
  runs['s4-blocked'].plan.experiment_design.planned_base_sizes = [2000]
  runs['s4-blocked'].allowed_actions = ['revise_design']
  runs['s4-blocked'].required_inputs = [{ action: 'revise_design', field: 'planned_base_sizes', reason: '计划规模超过可用数据。' }]
  runs['s4-readonly'] = run('s4-readonly', 'done', { readonly: true, allowed_actions: [], unavailable_evidence: ['missing-log'], evidence_notice: '历史日志已缺失，无法重新核查。', report_md: '离线历史结果，当前证据不可核查。' })
  runs['s4-needs_user'] = run('s4-needs_user', 'needs_user', { stage: 'experiment', stage_zh: '等待用户', steps: structuredClone(state.data.run.steps), timeline: structuredClone(state.data.run.timeline), pending_questions: [{ id: 'scale-question', kind: 'scale', topic: '评价规模', question: '本次使用哪一个样本规模？', why: '不同规模影响资源和结论范围。', options: [{ value: '100', label: '100 条样本' }, { value: '500', label: '500 条样本' }], default: '100', blocking: true, round: 1, answer: null }] })
  const history = Array.from({ length: 60 }, (_, index) => run(`s4-history-${String(index + 1).padStart(2, '0')}`, index < 3 ? 'running' : 'done', { title: index === 0 ? '最早记录独有检索词' : `同仓库研究 ${index + 1}`, started: started + Math.floor(index / 2), attempt: index + 1, verdict: index % 3 ? 'partially_reproduced' : 'blocked' }))
  for (const item of history) runs[item.id] = item
  const controls = { read: 200, listRead: 200, write: 200, previewWrite: null, importWrite: null, createWrite: null, repairWrite: 200, repairConfirmWrite: null, repairResult: { ok: true, root: 'fixture-workspace', message: '离线修复样本' }, continueWrite: 503, revisionWrite: 200, receiptRead: 200, rootConfigured: true, rootFallback: false, release: null, releasePreview: null, releaseCreate: null, releaseRepair: null, acceptedContinue: 0, revisionCount: 0, created: 0, repairs: 0 }
  const reads = []
  const receipts = new Map()
  const previews = new Map()
  const logResponses = new Map()
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  const failure = (route, status) => json(route, status === 422 ? { error: 'INVALID_REQUEST', detail: '复现请求格式无效', fields: [{ type: 'validation_error', loc: ['body'] }] } : status === 409 ? state.data.errors.conflict.body : state.data.errors.unavailable.body, status)
  const record = request => { const body = request.postData() ? request.postDataJSON() : null; state.writes.push({ path: new URL(request.url()).pathname, method: request.method(), body }); return body }
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):8000\/repro\//, async route => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (request.method() === 'GET') {
      reads.push(`${path}${url.search}`)
      if (path === '/repro/runs') {
        if (controls.listRead !== 200) return failure(route, controls.listRead)
        const q = (url.searchParams.get('q') ?? '').toLowerCase()
        const status = url.searchParams.get('status')
        const limit = Math.min(100, Number(url.searchParams.get('limit') ?? 25))
        const matches = history.filter(item => (!q || `${item.title} ${item.repo_url} ${item.plan?.target?.description ?? ''} ${item.plan?.notes ?? ''} ${item.plan?.experiment_design?.objective ?? ''}`.toLowerCase().includes(q)) && (!status || item.status === status)).sort((a, b) => b.started - a.started || b.id.localeCompare(a.id))
        const cursor = url.searchParams.get('cursor')
        const offset = cursor ? matches.findIndex(item => item.id === cursor) + 1 : 0
        const items = matches.slice(offset, offset + limit)
        return json(route, { items, next_cursor: offset + limit < matches.length ? items.at(-1).id : null, workspace_root_configured: controls.rootConfigured, workspace_root: { configured: controls.rootConfigured ? 'fixture-workspace' : null, effective: 'fixture-workspace', fallback: controls.rootFallback, note: controls.rootFallback ? '根目录需要修复' : null } })
      }
      const receiptMatch = path.match(/^\/repro\/runs\/([^/]+)\/requests\/([^/]+)$/)
      if (receiptMatch) return controls.receiptRead === 200 ? json(route, { receipt: receipts.get(`${receiptMatch[1]}:${receiptMatch[2]}`)?.receipt ?? null }) : failure(route, controls.receiptRead)
      const logs = path.match(/^\/repro\/runs\/([^/]+)\/steps\/([^/]+)\/logs\/(stdout|stderr)$/)
      if (logs) {
        const value = logResponses.get(`${logs[1]}:${logs[2]}:${logs[3]}`) ?? logResponses.get(`${logs[2]}:${logs[3]}`) ?? { status: 200, text: `离线 ${logs[3]} 样本\nrecall = 90\n` }
        return route.fulfill({ status: value.status, contentType: value.status === 200 ? 'text/plain' : 'application/json', body: value.status === 200 ? value.text : JSON.stringify({ error: 'EVIDENCE_UNAVAILABLE', message: value.text, detail: value.text }) })
      }
      const match = path.match(/^\/repro\/runs\/([^/]+)$/)
      if (match && runs[match[1]]) return controls.read === 200 ? json(route, runs[match[1]]) : failure(route, controls.read)
      return route.fallback()
    }
    const body = record(request)
    if (path === '/repro/sources/preview') {
      const result = controls.previewWrite ?? controls.write
      if (result === 'delayed') await new Promise(resolve => { controls.releasePreview = resolve })
      else if (result !== 200) return failure(route, result)
      const preview = { preview_id: `fixture-preview-${previews.size + 1}`, display_name: body.repo_url ?? body.path, manifest_hash: `fixture-manifest-${previews.size + 1}`, total_bytes: 1024, entry_count: 2, excluded_count: 1, commit: 'abcdef1234567890', entries: [{ path: 'README.md', type: 'file', size: 512 }, { path: 'tests/test_search.py', type: 'file', size: 512 }] }
      previews.set(preview.preview_id, preview)
      return json(route, preview)
    }
    if (path === '/repro/sources/import') {
      const preview = previews.get(body.preview_id)
      if (!preview || preview.manifest_hash !== body.manifest_hash) return failure(route, 409)
      const result = controls.importWrite ?? controls.write
      return result === 200 ? json(route, { ...preview, source_id: 'fixture-source' }) : failure(route, result)
    }
    if (path === '/repro/runs') {
      const result = controls.createWrite ?? controls.write
      if (result === 'notReceived') return route.abort('timedout')
      if (result === 'delayedLost' || result === 'delayed') await new Promise(resolve => { controls.releaseCreate = resolve })
      else if (typeof result === 'number' && result !== 200) return failure(route, result)
      const id = `s4-created-${++controls.created}`
      runs[id] = run(id, 'awaiting_approval', { title: '离线新建复现', started: started + 100 + controls.created, plan: { ...structuredClone(plan), target: body.verification_target ?? null, notes: body.notes ?? '' } })
      history.unshift(runs[id])
      return ['lost', 'delayedLost'].includes(result) ? route.abort('connectionreset') : json(route, runs[id])
    }
    if (path === '/repro/workspace-root/repair') {
      const response = body.dry_run ? controls.repairWrite : controls.repairConfirmWrite ?? controls.repairWrite
      if (typeof response === 'number' && response !== 200) return failure(route, response)
      if (body.dry_run) return json(route, { root: 'fixture-workspace', plan: ['离线预览：不会执行任何实际命令'] })
      if (response === 'notReceived') return route.abort('timedout')
      if (response === 'delayed') await new Promise(resolve => { controls.releaseRepair = resolve })
      controls.repairs += 1
      if (controls.repairResult.ok) controls.rootFallback = false
      return response === 'lost' ? route.abort('connectionreset') : json(route, controls.repairResult)
    }
    const action = path.match(/^\/repro\/runs\/([^/]+)\/(continue|plan\/revise-design|plan\/approve|execute|cancel|answers)$/)
    if (!action || !runs[action[1]]) { state.unmatched.push(`${request.method()} ${path}`); return failure(route, 503) }
    const current = runs[action[1]]
    const name = action[2]
    if (name === 'continue' || name === 'plan/revise-design') {
      const response = name === 'continue' ? controls.continueWrite : controls.revisionWrite
      if (typeof response === 'number' && response !== 200) return failure(route, response)
      if (response === 'notReceived') return route.abort('timedout')
      if (response === 'delayedLost') await new Promise(resolve => { controls.release = resolve })
      const requestId = body.client_request_id ?? body.request_id
      const key = `${current.id}:${requestId}`
      const previous = receipts.get(key)
      if (previous && previous.body !== JSON.stringify(body)) return failure(route, 409)
      let result = previous?.result
      if (!result) {
        if (name === 'continue') {
          controls.acceptedContinue += 1
          Object.assign(current, { status: 'running', rounds: current.rounds + 1, allowed_actions: ['cancel'] })
          result = structuredClone(current)
        } else {
          controls.revisionCount += 1
          result = run(`s4-revised-${controls.revisionCount}`, 'awaiting_approval', { attempt: current.attempt + 1, plan: { ...structuredClone(plan), version: current.plan.version + 1, hash: `fixture-plan-v${current.plan.version + 1}`, previous_run_id: current.id, previous_plan_hash: current.plan.hash, experiment_design: body.experiment_design } })
          runs[result.id] = result
        }
        result.request_receipt = { request_id: requestId, action: name === 'continue' ? 'continue' : 'revise_design', source_run_id: current.id, run_id: result.id, round: name === 'continue' ? result.rounds : null }
        receipts.set(key, { body: JSON.stringify(body), result: structuredClone(result), receipt: result.request_receipt })
      }
      return ['lost', 'delayedLost'].includes(response) ? route.abort('connectionreset') : json(route, result)
    }
    if (controls.write !== 200) return failure(route, controls.write)
    if (name === 'plan/approve') Object.assign(current, { status: 'approved', allowed_actions: ['execute'] })
    if (name === 'execute') Object.assign(current, { status: 'running', allowed_actions: ['cancel'] })
    if (name === 'cancel') Object.assign(current, { status: 'cancelled', allowed_actions: ['revise_design'] })
    if (name === 'answers') Object.assign(current, { status: 'running', pending_questions: [], allowed_actions: ['cancel'] })
    return json(route, current)
  })
  return { controls, runs, history, reads, receipts, previews, logResponses, design, plan, target, run }
}
