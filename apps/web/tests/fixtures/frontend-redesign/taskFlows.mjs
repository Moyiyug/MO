// Offline fixed-task scenarios, including a deliberately replayed/out-of-order
// event stream. The returned controls are test controls, never application state.
export async function installTaskFlows(page) {
  const state = page.__frontendAcceptance
  const at = '2026-11-13T00:00:00Z'
  const goal = '比较固定输入范围下的检索实现，说明评价方法、研究约束和仍需验证的条件。'
  const permissions = { allow_web_search: false, allow_repo_clone: false, allow_smoke_test: false, allow_dependency_install: false, has_gpu: false, max_runtime_minutes: 30 }
  const weights = { reproducibility: 0.3, documentation: 0.2, research_value: 0.2, engineering_fit: 0.2, extensibility: 0.1 }
  const nodes = ['paper_research', 'code_understanding', 'sandbox_runner', 'comparison', 'critic_review', 'report_writer']
  const approvalScope = { version: 1, action: 'smoke_test', fingerprint: `sha256:${'a'.repeat(64)}`, consequences: '批准后立即在各仓库的任务沙箱目录尝试运行以下完整命令，并继续工作流。命令可能写入文件或访问网络；原有命令白名单、沙箱和网络审批仍生效。此授权不代表复现成功。', targets: [
    { repo_url: 'https://github.com/fixture/search-a', command: 'python -m pytest tests/test_retrieval_contract.py --maxfail=1 --disable-warnings --strict-markers -k fixed_input_retrieval_scope_end_marker' },
    { repo_url: 'https://github.com/fixture/search-b', command: 'python -m pytest tests/test_index_contract.py -k retained_evidence_end_marker' },
  ] }
  const steps = nodes.map((node, index) => ({ id: `s5-step-${index + 1}`, node_id: node, title: ['核对资料范围', '理解实现路径', '检查复现条件', '比较取舍', '审查证据边界', '编写研究报告'][index], description: `${goal}这是离线页面样本，不执行真实调研。`, tool: node, risk_level: index === 2 ? 'high' : 'low', requires_approval: index === 2, expected_outputs: ['可以复查的证据和未验证边界'], depends_on: index ? [nodes[index - 1]] : [], user_editable: true, status: 'pending' }))
  const task = (id, status, extra = {}) => ({ task_id: id, goal: `${goal.repeat(7)}完整目标末尾标记。`, status, repo_urls: [], paper_urls: [], research_mode: 'paper_only', output_language: 'zh', template: null, permissions: structuredClone(permissions), created_at: at, updated_at: at, blocking: null, ...extra })
  const tasks = {
    's5-plan': task('s5-plan', 'WAITING_USER_APPROVAL'),
    's5-clarify': task('s5-clarify', 'WAITING_USER_CLARIFICATION'),
    's5-candidates': task('s5-candidates', 'WAITING_USER_APPROVAL', { research_mode: 'repo' }),
    's5-approved': task('s5-approved', 'PLAN_APPROVED'),
    's5-workflow': task('s5-workflow', 'EXECUTING', { research_mode: 'repo', repo_urls: approvalScope.targets.map(target => target.repo_url), blocking: { kind: 'step_approval', node: 'sandbox_runner', reason_code: 'smoke_test_approval', reason: '需要批准本次验证步骤', required_action: 'approve_step', interrupt_id: 's5-step-interrupt-1', approval_scope: structuredClone(approvalScope), approval_unavailable_reason: null } }),
    's5-report': task('s5-report', 'REPORT_DRAFT'),
    's5-failed': task('s5-failed', 'FAILED', { blocking: { kind: 'failure', node: 'sandbox_runner', reason: '验证未完成，等待核对条件' } }),
  }
  const candidate = (name, selected = false) => ({ repo_url: `https://github.com/fixture/${name}`, repo_name: `fixture/${name}`, description: goal.repeat(3), stars: 1, language: 'Python', pushed_at: at, topics: ['offline'], relevance_score: 0.5, relevance_reason: '离线候选，仅供界面测试', selected, discovered_by: 'user_seed' })
  const candidates = [candidate('search-a'), candidate('search-b'), candidate('search-c')]
  const plans = Object.fromEntries(Object.values(tasks).map(item => [item.task_id, {
    id: `plan-${item.task_id}`, task_id: item.task_id, task_summary: item.goal, confirmed_context: ['固定输入范围；全部内容均为离线样本'], unknowns: ['实际运行结果尚未获得'], clarifying_questions: item.task_id === 's5-clarify' ? [{ id: 'scope', question: '本次研究优先回答什么问题？', options: ['理解实现', '评价复现条件'], answer: null, required: true, why: '决定后续计划的检查范围。' }] : [], proposed_steps: structuredClone(steps), report_rubric: { weights: structuredClone(weights) }, risk_summary: ['执行、下载和模型调用仍需服务端许可'], approval_required: true, repo_candidates: item.task_id === 's5-candidates' ? candidates : [], research_mode: item.research_mode, created_at: at,
  }]))
  const controls = { taskRead: 200, planRead: 200, progressRead: 200, write: 200, stream: true, streamReads: 0, nextStepBlocking: null }
  const reads = []
  const events = [
    { seq: 1, node: 'paper_research', status: 'completed', output_summary: '离线资料已列出', logs: ['离线记录一'] },
    { seq: 3, node: 'code_understanding', status: 'completed', output_summary: '离线路径已整理', logs: ['离线记录二'] },
    { seq: 2, node: 'paper_research', status: 'running', output_summary: '较旧事件，不应使节点退回运行中' },
    { seq: 3, node: 'code_understanding', status: 'completed', output_summary: '重复事件，不应重复追加' },
    { seq: 4, node: 'sandbox_runner', status: 'waiting_user', input_summary: '执行测试命令需要单独许可', logs: ['本次尚未执行'], next_action: 'approve_step' },
  ].map(event => ({ ...event, task_id: 's5-workflow', evidence_ids: [], created_at: at }))
  const progress = { task_id: 's5-workflow', status: 'not_started', phase: 'idle', phase_label: '尚未生成', message: '本次尚未开始生成报告', progress_percent: 0, phase_index: 0, phase_count: 6, phase_completed_items: null, phase_total_items: null, current_section_key: null, current_section_label: null, started_at: null, updated_at: at, observed_at: at, elapsed_seconds: 0, stage_elapsed_seconds: 0, estimated_remaining_seconds_low: null, estimated_remaining_seconds_high: null, wait_state: 'idle', can_leave_page: true, recovery: null }
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  const failure = (route, status) => json(route, status === 409 ? state.data.errors.conflict.body : state.data.errors.unavailable.body, status)
  const record = request => { const body = request.postData() ? request.postDataJSON() : null; state.writes.push({ path: new URL(request.url()).pathname, method: request.method(), body }); return body }
  await page.route('**/api/meta/defaults', route => route.request().method() === 'GET' ? json(route, { permissions }) : route.fallback())
  await page.route(/^http:\/\/(?:127\.0\.0\.1|localhost):8000\/api\/tasks(?:\/|\?|$)/, async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname
    if (request.method() === 'GET') {
      reads.push(`${path}${url.search}`)
      if (path === '/api/tasks' || path === '/api/tasks/page') {
        // List endpoints return repository rows; live blocking/context are
        // projected only by the detail endpoint in the current backend.
        const items = Object.values(tasks).map(item => ({ ...item, blocking: null, execution_context: null }))
        return controls.taskRead === 200 ? json(route, path.endsWith('/page') ? { items, total: items.length, limit: Number(url.searchParams.get('limit') ?? 25), offset: 0 } : items) : failure(route, controls.taskRead)
      }
      const match = path.match(/^\/api\/tasks\/(s5-[^/]+)(?:\/(.+))?$/)
      if (!match || !tasks[match[1]]) return route.fallback()
      const current = tasks[match[1]], resource = match[2]
      if (!resource) return controls.taskRead === 200 ? json(route, current) : failure(route, controls.taskRead)
      if (resource === 'plan') return controls.planRead === 200 ? json(route, plans[current.task_id]) : failure(route, controls.planRead)
      if (resource === 'plan-generation') return json(route, { task_id: current.task_id, task_status: current.status, state: 'ready', has_plan: true, plan_version: 1 })
      if (resource === 'repo-candidates') return json(route, { task_id: current.task_id, candidates: current.task_id === 's5-candidates' ? candidates : [], discovery_note: null })
      if (resource === 'report/progress') return controls.progressRead === 200 ? json(route, { ...progress, task_id: current.task_id }) : failure(route, controls.progressRead)
      if (resource === 'events') {
        controls.streamReads += 1
        const since = Number(url.searchParams.get('since') ?? 0)
        const body = controls.stream && current.task_id === 's5-workflow' ? events.filter(event => event.seq > since).map(event => `event: node\ndata: ${JSON.stringify(event)}\n\n`).join('') : ': offline idle\n\n'
        return route.fulfill({ status: 200, contentType: 'text/event-stream', body })
      }
      return route.fallback()
    }
    const body = record(request)
    if (controls.write === 'lost') return route.abort('connectionreset')
    if (controls.write !== 200) return failure(route, controls.write)
    if (path === '/api/tasks') {
      tasks['s5-created'] = task('s5-created', 'PLANNING', body)
      plans['s5-created'] = { ...structuredClone(plans['s5-plan']), task_id: 's5-created', id: 'plan-s5-created', task_summary: body.goal }
      return json(route, { task_id: 's5-created', status: 'PLANNING' })
    }
    const match = path.match(/^\/api\/tasks\/(s5-[^/]+)\/(approve-plan|execute|clarifications|repo-candidates|steps\/[^/]+\/approve|report\/recovery|decisions)$/)
    if (!match || !tasks[match[1]]) { state.unmatched.push(`${request.method()} ${path}`); return failure(route, 503) }
    const current = tasks[match[1]], resource = match[2]
    if (resource === 'approve-plan') {
      if (body.expected_plan_id && body.expected_plan_id !== plans[current.task_id].id) return failure(route, 409)
      current.status = 'PLAN_APPROVED'
      return json(route, { plan: plans[current.task_id], status: current.status })
    }
    if (resource === 'execute') {
      if (current.execution_context && Object.entries(current.execution_context).some(([key, value]) => body?.[key] !== value)) return failure(route, 409)
      const recovered = Boolean(current.execution_context)
      current.status = 'EXECUTING'
      current.execution_context = null
      current.blocking = null
      if (recovered) {
        Object.assign(progress, { status: 'running', wait_state: 'active', recovery: null, message: '离线模拟：已接受单独开始请求。', can_leave_page: true })
        events.push({ task_id: current.task_id, seq: Math.max(...events.map(event => event.seq)) + 1, node: 'report_writer', status: 'running', evidence_ids: [], logs: ['离线模拟恢复状态'], created_at: at })
      }
      return json(route, { task_id: current.task_id, status: current.status })
    }
    if (resource === 'clarifications') {
      for (const answer of body.answers) {
        const question = plans[current.task_id].clarifying_questions.find(item => item.id === answer.question_id)
        if (question) question.answer = answer.answer
      }
      current.status = 'WAITING_USER_APPROVAL'
      return json(route, plans[current.task_id])
    }
    if (resource === 'repo-candidates') {
      current.repo_urls = body.selected_repo_urls
      for (const item of candidates) item.selected = body.selected_repo_urls.includes(item.repo_url)
      return json(route, { task_id: current.task_id, candidates, discovery_note: null })
    }
    // An accepted approval is not a completed node: tests advance the event
    // stream separately to exercise the server reconciliation boundary.
    if (resource.startsWith('steps/')) {
      // Simulate another actor replacing the pending object after it was read,
      // exactly when the old screen submits. No timing-based browser race.
      if (controls.nextStepBlocking) {
        current.blocking = structuredClone(controls.nextStepBlocking)
        controls.nextStepBlocking = null
      }
      const blocking = current.blocking
      if (body.interrupt_id && body.interrupt_id !== blocking?.interrupt_id) return failure(route, 409)
      if (body.approved && (!blocking?.approval_scope || body.interrupt_id !== blocking.interrupt_id || body.approval_fingerprint !== blocking.approval_scope.fingerprint)) return failure(route, 409)
      if (!body.approved) {
        current.status = 'FAILED'
        current.blocking = { kind: 'replan', node: resource.split('/')[1], interrupt_id: `${blocking?.interrupt_id}-replan`, reason: '此步骤已拒绝。请重新规划后审阅。', required_action: '重新规划' }
        events.push({ task_id: current.task_id, seq: Math.max(...events.map(event => event.seq)) + 1, node: resource.split('/')[1], status: 'failed', error_message: '此步骤已拒绝。请重新规划后审阅。', evidence_ids: [], logs: [], created_at: at })
      }
      return json(route, { task_id: current.task_id, step_id: resource.split('/')[1], status: body.approved ? 'resume_pending' : 'failed' })
    }
    if (resource === 'decisions' || resource === 'report/recovery') {
      const action = body.action
      const resume = action === 'approve_retry' || action === 'choose_bounded_report'
      current.status = resume ? 'PLAN_APPROVED' : action === 'reject' ? 'FAILED' : 'REPLANNING'
      const context = resume ? { interrupt_id: progress.recovery?.interrupt_id ?? 's5-report-interrupt', expected_plan_version: progress.recovery?.expected_plan_version ?? 1, expected_input_fingerprint: 'fixture-input-fingerprint' } : null
      current.execution_context = context
      const decision = { request_id: 's5-recovery-request', status: resume ? 'resume_pending' : action === 'reject' ? 'rejected' : 'replan_required', task_status: current.status, requires_explicit_execute: action !== 'reject', next_action: resume ? 'execute' : action === 'reject' ? 'rejected' : 'replan_required', execution_context: context, approved_budget: body.budget ?? body.approved_budget ?? null, grant_id: resume ? 's5-recovery-grant' : null }
      return json(route, resource === 'decisions' ? { decision, execution_started: false } : decision)
    }
    return json(route, { task_id: current.task_id, status: current.status })
  })
  return { controls, tasks, plans, candidates, events, reads, progress, weights, goal, steps, approvalScope }
}
