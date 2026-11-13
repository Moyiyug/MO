// Synthetic learning and settings responses; no model, persistence, or remote memory is used.
export async function installLearningFlows(page) {
  const state = page.__frontendAcceptance
  const controls = { guidedAction: 503, guidedStart: 'lost', guidedRead: 200, settingsWrite: 409, settingsRead: 200, releaseSettings: null, masteryWrite: 503, progressWrite: 503, releaseProgress: null, releaseMastery: null, memoryWrite: 503 }
  const long = '需要先固定评价范围和输入条件，再用可复查证据判断结果。'
  const guided = {
    suggested_goal: '读懂检索与验证', weak_concepts: [],
    session: {
      id: 'guided-flow', status: 'active', goal: `理解验证过程。${long.repeat(4)}`, level: 'mainline', level_label: '读懂主流程', phase: 'checking', busy: null, error: null, current_step: 1,
      steps: Array.from({ length: 4 }, (_, index) => ({ index, concept: `concept-${index}`, title: `第 ${index + 1} 步：${long.repeat(2)}`, objective: long, anchors: ['S1.1'], status: index === 0 ? 'mastered' : index === 1 ? 'current' : 'pending', mastery: index === 0 ? { status: 'mastered', score: 1 } : null })),
      lesson: { concept: '评价范围', conclusion: long, points: [long, long], code: null, code_note: '', details: `${long.repeat(8)} [S1.1]`, refs: ['S1.1'] },
      check: { question: `请说明为什么要固定输入条件。${long.repeat(5)}`, kind: 'short', options: [], code: null, code_ref: null, refs: ['S1.1'] },
      attempts: 0, hint_level: 0, hints: [], feedback: [], asides: [], remediation: null, summary: null, updated_at: '2026-11-13T00:00:00Z',
    },
  }
  const question = { id: 'q-long', type: 'choice', question: `应如何比较两个实现？${long.repeat(6)}`, code: null, code_ref: null, options: [`固定同一输入。${long.repeat(5)}`, `仅凭一次运行结束判断。${long.repeat(5)}`], answer: `固定同一输入。${long.repeat(5)}`, explanation: long.repeat(5), refs: ['S1.1'], concept: '评价范围' }
  const glossary = { id: 'g-long', term: 'VeryLongUnbrokenConceptIdentifierForNarrowPanelReadingAndActionAccess'.repeat(2), explanation: long.repeat(10), location: 'S1.1', refs: ['S1.1'] }
  const nodes = Array.from({ length: 3 }, (_, index) => ({ id: `n-${index}`, kind: index === 0 ? 'entry' : 'step', title: `步骤 ${index + 1} ${long.repeat(2)}`, symbol: `function_identifier_${index}`, file: 'offline/example.py', line_start: 1, line_end: 3, layer: null, parent: null, refs: ['S1.1'], desc: long.repeat(5), debug_tip: null, inferred: false, snippet: null }))
  const graph = { version: 2, origin: 'model', summary: long, refs: ['S1.1'], paths: [{ id: 'path-long', title: `可独立阅读的步骤列表。${long.repeat(3)}`, summary: long, refs: ['S1.1'], nodes, edges: nodes.slice(1).map((node, index) => ({ from: nodes[index].id, to: node.id, kind: 'call', label: null })), files: ['offline/example.py'], stats: { steps: 3, files: 1, loops: 0, branches: 0, inferred: 0, citations: 3 } }], issues: [] }
  const notes = [
    { ...state.data.note, id: 'quiz-flow', title: '离线长题干与长选项测验', origin: 'studio', kind: 'quiz', content: '', meta: { quiz: [question], progress: { answers: {} } } },
    { ...state.data.note, id: 'glossary-flow', title: '离线术语掌握度反馈', origin: 'studio', kind: 'glossary', content: '', meta: { glossary: [glossary] } },
    { ...state.data.note, id: 'callpath-flow', title: '离线调用路径与列表替代', origin: 'studio', kind: 'call_paths', content: '', meta: { callgraph: graph } },
  ]
  const memory = { id: 'memory-flow', scope: 'user', scope_id: null, kind: 'preference', content: long.repeat(12), source_ref: null, status: 'proposed', superseded_by: null, confidence: 1, created_at: '2026-11-13T00:00:01Z', updated_at: '2026-11-13T00:00:01Z', op: 'propose', replaced_id: null, replaced_content: null }
  const memories = [memory]
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  const record = route => { const request = route.request(); const body = request.postData() ? request.postDataJSON() : null; state.writes.push({ path: new URL(request.url()).pathname, method: request.method(), body }); return body }
  await page.route('**/api/notebooks/fx-notebook/guided', route => json(route, controls.guidedRead === 200 ? guided : state.data.errors.unavailable.body, controls.guidedRead))
  await page.route('**/api/notebooks/fx-notebook/guided/start', route => {
    record(route)
    if (controls.guidedStart === 'lost') return route.abort('connectionreset')
    return json(route, state.data.errors.unavailable.body, controls.guidedStart)
  })
  await page.route('**/api/notebooks/fx-notebook/guided/action', route => {
    const body = record(route)
    if (controls.guidedAction === 'lost') return route.abort('connectionreset')
    if (controls.guidedAction === 'serverFailedLost' || controls.guidedAction === 'partialFailedLost') {
      guided.session.updated_at = '2026-11-13T00:00:03Z'
      guided.session.error = controls.guidedAction === 'serverFailedLost' ? '批改失败，请再提交一次。' : '提示生成失败，请再点一次。'
      if (controls.guidedAction === 'partialFailedLost') {
        guided.session.attempts += 1
        guided.session.feedback.push({ answer: body.text, verdict: 'wrong', score: 0, text: '评分已经记录，还需要补充评价边界。', missing: ['评价边界'] })
      }
      return route.abort('connectionreset')
    }
    if (controls.guidedAction === 'hintLost') {
      guided.session.hint_level += 1
      guided.session.hints.push({ level: guided.session.hint_level, text: '先考虑输入边界和比较条件。', code: null })
      guided.session.updated_at = '2026-11-13T00:00:02Z'
      return route.abort('connectionreset')
    }
    if (controls.guidedAction !== 200) return json(route, state.data.errors.unavailable.body, controls.guidedAction)
    if (body.action === 'answer') { guided.session.phase = 'answered'; guided.session.attempts += 1; guided.session.steps[1].status = 'mastered'; guided.session.steps[1].mastery = { status: 'mastered', score: 1 }; guided.session.feedback.push({ answer: body.text, verdict: 'correct', score: 1, text: '已说明输入范围和评价方法。', missing: [] }) }
    return json(route, guided)
  })
  await page.route('**/api/notebooks/fx-notebook/notes', route => json(route, notes))
  await page.route('**/api/notebooks/fx-notebook/notes/*', async route => {
    if (route.request().method() !== 'PATCH') return route.fallback()
    record(route)
    if (controls.progressWrite === 'delayedLost') await new Promise(resolve => { controls.releaseProgress = resolve })
    return ['lost', 'delayedLost'].includes(controls.progressWrite) ? route.abort('connectionreset') : json(route, state.data.errors.unavailable.body, controls.progressWrite)
  })
  await page.route('**/api/notebooks/fx-notebook/mastery', async route => {
    if (route.request().method() === 'GET') return json(route, [])
    record(route)
    if (controls.masteryWrite === 'delayedLost') await new Promise(resolve => { controls.releaseMastery = resolve })
    if (['lost', 'delayedLost'].includes(controls.masteryWrite)) return route.abort('connectionreset')
    return json(route, state.data.errors.unavailable.body, controls.masteryWrite)
  })
  await page.route('**/api/notebooks/fx-notebook/settings', async route => {
    if (route.request().method() === 'GET') return json(route, controls.settingsRead === 200 ? state.data.settings : state.data.errors.unavailable.body, controls.settingsRead)
    const body = record(route)
    if ('guided' in body) { state.data.settings = { ...state.data.settings, ...body, revision: state.data.settings.revision + 1 }; return json(route, state.data.settings) }
    if (controls.settingsWrite === 'delayed' || controls.settingsWrite === 'delayedLost') await new Promise(resolve => { controls.releaseSettings = resolve })
    if (controls.settingsWrite === 'delayed' || controls.settingsWrite === 'delayedLost' || controls.settingsWrite === 200) {
      const patch = { ...body }
      delete patch.expected_revision
      state.data.settings = { ...state.data.settings, ...patch, revision: state.data.settings.revision + 1 }
      if (controls.settingsWrite === 'delayedLost') return route.abort('connectionreset')
      return json(route, state.data.settings)
    }
    return json(route, controls.settingsWrite === 409 ? state.data.errors.conflict.body : state.data.errors.unavailable.body, controls.settingsWrite)
  })
  await page.route('**/api/conversations/fx-notebook/memory-events', route => json(route, { compactions: [], memories }))
  await page.route('**/api/memory/memory-flow/*', route => { record(route); return controls.memoryWrite === 'lost' ? route.abort('connectionreset') : json(route, state.data.errors.unavailable.body, controls.memoryWrite) })
  return { controls, guided, notes, question, glossary, graph, memory, memories }
}
