// All five proposal stages and mutation failures are synthetic. No task is created outside Page routes.
export async function installProposalFlows(page) {
  const state = page.__frontendAcceptance
  const controls = { stage: 'intake', read: 200, contractWrite: 503, derive: 503, canDerive: false, releaseContract: null, releaseDerive: null, deriveCalls: 0, checkpoint: 503, releaseCheckpoint: null }
  const stages = ['intake', 'landscape', 'converge', 'vet', 'contract']
  const long = '明确输入规模、评价方法与停止条件，使用可追溯证据判断研究结果。'
  const contract = { research_question: '如何在相同输入条件下比较检索系统？', scope: ['固定输入范围'], inclusion_criteria: ['可复查代码与数据'], exclusion_criteria: ['没有对应运行记录的结论'], success_criteria: ['记录质量与耗时'], assumptions: ['本例仅供离线界面检查'], unknowns: ['尚未运行'], must_cover: ['停止条件'], version: 1 }
  const node = { id: 'map-one', label: `评价边界与数据规模。${long.repeat(3)}`, summary: long.repeat(6), prereqs: [], status: 'untested', attempts: 0, last_answer: null, question: { stem: '哪些内容需要预先固定？', options: ['输入与评价方法', '只固定结论'] } }
  const populated = {
    ...state.data.proposal, contract, intake: { motivation: long, constraints: [long, '离线样本，不进行实际实验'], seeds: ['研究方向待讨论'] },
    scan: [{ id: 'scan-one', kind: 'paper', title: '离线文献条目', summary: long.repeat(3), reliability: 'unknown' }],
    landscape: [{ id: 'landscape-one', family: '检索系统', title: long.repeat(3), summary: long.repeat(6), refs: [], representative: ['离线文献条目'], label: null }],
    knowledge_map: { nodes: [node, { ...node, id: 'map-two', label: '运行记录与对照条件', prereqs: ['map-one'] }, { ...node, id: 'map-three', label: '证据与结论的对应关系', prereqs: ['map-two'] }], edges: [{ id: 'edge-one', source: 'map-one', target: 'map-two', kind: 'prereq' }, { id: 'edge-two', source: 'map-two', target: 'map-three', kind: 'prereq' }] }, gaps: [{ id: 'gap-one', concept: '评价方法', reason: long, status: 'open', origin: 'fixture' }],
    directions: [{ id: 'direction-one', title: '固定数据范围进行比较', summary: long.repeat(4), research_question: contract.research_question, recommended: false, critiques: [{ id: 'critique-one', kind: 'feasibility', severity: 'high', text: long.repeat(5), evidence: [], resolution: null }] }],
    chosen_direction: 'direction-one', experiment_design: { schema_version: 1, objective: long, total_samples: 1000, held_out_samples: 100, disjoint_query_base: true, planned_base_sizes: [], evaluation_goal: 'same_corpus_accuracy', returned_k: 10, truth_k: 10 }, experiment_review: { schema_version: 1, design_hash: 'fixture-design-v1', source_binding: 'fixture-sources-v1', status: 'needs_information', checked_fields: ['total_samples'], unconfirmed_fields: ['planned_base_sizes'], issues: [{ code: 'MISSING_INPUT', field: 'planned_base_sizes', severity: 'question', message: '请声明计划数据规模，当前没有验证记录。' }] },
    contract_versions: [{ version: 1, at: '2026-11-13T00:00:00Z', contract: structuredClone(contract) }],
    task_proposals: [1, 2].map(index => ({ id: `proposal-task-${index}`, title: `离线任务 ${index}：${long.repeat(3)}`, goal: long.repeat(3), template: 'research', research_mode: 'paper_only', repo_urls: [], paper_urls: [], task_id: null })),
  }
  // ProposalService.gate only adds false can_force/can_derive for blocking design checks.
  // It does not send can_derive:true; the final stage always has ok:false (no next stage).
  const gate = () => {
    if (['converge', 'vet', 'contract'].includes(controls.stage) && !controls.canDerive) return { ok: false, reason: '请先补充评价条件', can_force: false, can_derive: false }
    if (controls.stage === 'contract') return { ok: false, reason: '已是最后一步：确认契约并派生任务' }
    if (controls.stage === 'vet') return { ok: false, reason: '还有 1 条中/高风险质询未处理（接受 / 反驳 / 记为假设）' }
    return { ok: true, reason: null }
  }
  const view = () => ({ ...populated, stage: controls.stage, stages: state.data.proposal.stages.map((item, index) => ({ ...item, state: index < stages.indexOf(controls.stage) ? 'done' : item.id === controls.stage ? 'active' : 'todo' })), gate: gate(), frontier: populated.frontier ?? null })
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  const record = route => { const request = route.request(); const body = request.postData() ? request.postDataJSON() : null; state.writes.push({ path: new URL(request.url()).pathname, method: request.method(), body }); return body }
  await page.route('**/api/proposals/fx-proposal', route => json(route, controls.read === 200 ? view() : state.data.errors.unavailable.body, controls.read))
  await page.route('**/api/proposals/fx-proposal/contract', async route => {
    const body = record(route)
    if (controls.contractWrite === 'delayed') await new Promise(resolve => { controls.releaseContract = resolve })
    else if (controls.contractWrite !== 200 && controls.contractWrite !== 'acceptedLost') return json(route, controls.contractWrite === 409 ? state.data.errors.conflict.body : state.data.errors.unavailable.body, controls.contractWrite)
    // Plain text saves do not publish a version or re-run checks, but _save marks
    // the stored experiment review stale when any contract field changes.
    populated.contract = { ...populated.contract, ...body }
    controls.canDerive = false
    populated.experiment_review = { ...populated.experiment_review, status: 'needs_information', checked_fields: [], unconfirmed_fields: ['experiment_design'], issues: [{ code: 'DESIGN_REVIEW_STALE', field: 'experiment_design', severity: 'question', message: '契约条件或引用来源已变化，请重新核对实验设计。' }] }
    if (controls.contractWrite === 'acceptedLost') return route.abort('connectionreset')
    return json(route, view())
  })
  await page.route('**/api/proposals/fx-proposal/derive', async route => {
    const body = record(route)
    controls.deriveCalls += 1
    if (controls.derive === 'delayed') await new Promise(resolve => { controls.releaseDerive = resolve })
    else if (controls.derive !== 200 && controls.derive !== 'acceptedLost') return json(route, state.data.errors.unavailable.body, controls.derive)
    populated.contract = { ...populated.contract, version: (populated.contract.version ?? 0) + 1 }
    populated.contract_versions.push({ version: populated.contract.version, at: '2026-11-13T00:01:00Z', contract: structuredClone(populated.contract) })
    populated.task_proposals = populated.task_proposals.map(item => body.proposal_ids.includes(item.id) ? { ...item, task_id: `derived-${item.id}` } : item)
    if (controls.derive === 'acceptedLost') return route.abort('connectionreset')
    return json(route, view())
  })
  await page.route('**/api/proposals/fx-proposal/checkpoint', async route => {
    const body = record(route)
    if (controls.checkpoint === 'delayed') await new Promise(resolve => { controls.releaseCheckpoint = resolve })
    else if (controls.checkpoint !== 200) return json(route, state.data.errors.unavailable.body, controls.checkpoint)
    const selected = populated.knowledge_map.nodes.find(node => node.id === body.node_id)
    const correct = body.choice === 0
    selected.status = correct ? 'mastered' : 'gap'
    selected.attempts += 1
    selected.last_answer = body.choice
    selected.question = { ...selected.question, answer_index: 0, explain: '应先固定输入和评价方法，再解释结果。' }
    const result = { node_id: selected.id, correct, status: selected.status, answer_index: 0, explain: '应先固定输入和评价方法，再解释结果。', your_answer: body.choice == null ? null : selected.question.options[body.choice], correct_answer: selected.question.options[0] }
    return json(route, { ...view(), result })
  })
  await page.route('**/api/tasks/derived-proposal-task-**', route => {
    if (route.request().method() !== 'GET') return route.fallback()
    const path = new URL(route.request().url()).pathname
    const match = path.match(/^\/api\/tasks\/(derived-proposal-task-[12])(?:\/(.+))?$/)
    if (!match) return route.fallback()
    const id = match[1], resource = match[2]
    const task = { ...state.data.task, id, proposal_id: populated.id, research_mode: 'paper_only', status: 'WAITING_USER_APPROVAL', goal: '离线派生任务：等待明确批准', current_plan_version: 1 }
    if (!resource) return json(route, task)
    if (resource === 'plan') return json(route, {
      id: `plan-${id}`, task_id: id, task_summary: task.goal, confirmed_context: ['仅用于来源开题回跳验收'], unknowns: [], clarifying_questions: [],
      proposed_steps: [{ id: 'offline-plan-step', node_id: 'paper_research', title: '核对来源', description: '离线示例，未执行任何调研', tool: 'paper_research', risk_level: 'high', requires_approval: true, expected_outputs: ['待核对的材料'], depends_on: [], user_editable: true, status: 'pending' }],
      report_rubric: { weights: { reproducibility: 0.3, documentation: 0.2, research_value: 0.2, engineering_fit: 0.2, extensibility: 0.1 } }, risk_summary: ['尚未批准或执行'], approval_required: true, repo_candidates: [], research_mode: 'paper_only', created_at: '2026-11-13T00:00:00Z',
    })
    if (resource === 'plan-generation') return json(route, { task_id: id, task_status: task.status, state: 'ready', has_plan: true, plan_version: 1 })
    if (resource === 'repo-candidates') return json(route, { task_id: id, candidates: [], discovery_note: null })
    return route.fallback()
  })
  const allowDerivation = () => {
    controls.canDerive = true
    populated.experiment_design.planned_base_sizes = [200]
    populated.experiment_review = { ...populated.experiment_review, status: 'conditionally_consistent', checked_fields: ['total_samples', 'planned_base_sizes'], unconfirmed_fields: [], issues: [] }
  }
  return { controls, populated, stages, view, allowDerivation }
}
