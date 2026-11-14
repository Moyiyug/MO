// Versioned evidence/report fixtures. Historical evidence intentionally differs
// from the current collection so mixing those two APIs is observable.
export async function installResearchFlows(page) {
  const state = page.__frontendAcceptance
  const taskId = 's5-report', at = '2026-11-13T00:00:00Z'
  const paragraph = '本节只说明固定输入下的比较方法。代码声明、实验观察和研究建议需要分别阅读；没有运行记录时，结果仍属于待验证内容。'
  const controls = { read: 200, regenerate: 409, regenerateReview: false, releaseRegenerate: null, onRegenerateAccepted: null, preview: 200, previewApprove: 200, comparisonWrite: 200, readerContract: undefined, confirm: 200, quality: 'conditional', evidenceRead: 200, latestVersion: 2, boundedConfirm: false }
  const reads = []
  const regenerations = new Map()
  const regenerationPlans = new Map()
  const previewRequests = new Map()
  const claim = { id: 'fixture-claim', claim: '尚未取得完整运行证据。', label: 'pending', evidence_ids: [], confidence: 0, requires_user_review: true }
  const provenance = { builder_name: 'offline_fixture', builder_version: '1', authoring_source: 'deterministic_builder', plan_version: 1, input_artifact_versions: {}, input_evidence_ids: ['s5-evidence-old'], source_fingerprint: 'fixture', model_profile_id: null, generation_reason: 'offline', warnings: ['仍需核查实际运行结果'] }
  const payloads = {
    research_brief: { research_question: '如何比较同一输入范围的检索实现？', objectives: ['明确评价边界'], scope: ['固定测试集合'], assumptions: ['输入一致'], constraints: ['离线样本'], inclusion_criteria: ['可核查来源'], exclusion_criteria: ['无来源断言'], success_criteria: ['说明证据边界'], unknowns: ['真实运行结果'] },
    research_landscape: { method_families: [{ id: 'family', name: '检索方法', description: paragraph }], entities: [{ id: 'entity', entity_type: 'repository', name: '离线示例实现', summary: paragraph, evidence_ids: ['s5-evidence-old'] }], relationships: [], field_gaps: ['没有统一运行样本'], source_coverage: { repository_count: 1, paper_count: 0, web_count: 0, approach_count: 1, notes: [] } },
    evidence_map: { claim_evidence_links: [], contradictions: [{ topic: '样本范围', left: { summary: '仅小样本', evidence_ids: ['s5-evidence-old'] }, right: { summary: '完整范围未验证', evidence_ids: ['s5-evidence-missing'] }, resolution_status: 'unresolved' }], coverage_gaps: [{ topic: '运行结果', reason: '没有日志', required_evidence: ['运行日志'] }], source_strength_summary: { strong: 0, medium: 1, weak: 0, notes: [] }, unresolved_questions: ['完整范围表现如何？'] },
    method_assessment: { methods: [{ method_id: 'method-a', name: '方案 A', conceptual_contribution: paragraph, empirical_support: '未运行', implementation_maturity: '静态材料', reproducibility: '待验证', transferability: '未确定', limitations: ['离线样本'], comparison_evidence: [] }] },
    experiment_plan: { hypotheses: [], baselines: ['方案 A'], variables: { independent: ['实现'], dependent: ['质量'], controlled: ['输入'] }, datasets: ['离线样本'], metrics: ['准确率'], ablations: [], resource_requirements: ['CPU'], falsification_criteria: ['没有可复查提升'], expected_outputs: ['运行日志'], execution_risks: ['尚未批准执行'] },
    decision_memo: { decision_scope: '后续验证范围', recommendations: [{ scenario: '固定样本', recommendation: '先验证输入与日志', rationale: paragraph, evidence_ids: ['s5-evidence-old'], requires_user_review: true }], alternatives: [{ name: '扩大输入', tradeoffs: ['更多资源且需重新审批'], evidence_ids: [] }], decision_triggers: [], limitations: ['尚未实际验证'], required_next_checks: ['取得运行日志'], confidence_statement: '证据有限' },
  }
  const artifacts = Object.fromEntries(Object.entries(payloads).map(([type, payload]) => [type, [1, 2].map(version => ({ id: `s5-${type}-${version}`, task_id: taskId, artifact_type: type, version, schema_version: '1.0', payload: structuredClone(payload), claims: [structuredClone(claim)], evidence_ids: ['s5-evidence-old', 's5-evidence-missing'], provenance, created_at: at, supersedes_id: version > 1 ? `s5-${type}-1` : null }))]))
  const summary = artifact => ({ artifact_type: artifact.artifact_type, artifact_id: artifact.id, version: artifact.version, created_at: at, available_versions: artifacts[artifact.artifact_type].map(item => item.version), provenance, evidence_coverage: { referenced_count: 2, resolved_count: 1, missing_count: 1 }, blocker_count: 1, current_snapshot_reference: { artifact_type: artifact.artifact_type, artifact_id: artifact.id, version: artifact.version } })
  const evidence = [
    { id: 's5-evidence-current', task_id: taskId, source_type: 'repo_file', source_uri: 'https://example.invalid/current', locator: 'README.md:20', quote_or_summary: '最新集合专属文字；不应出现在历史报告证据中。', strength: 'strong', used_by: [], created_at: at },
    { id: 's5-evidence-weak', task_id: taskId, source_type: 'paper', source_uri: 'https://example.invalid/paper', locator: '3.2', quote_or_summary: '论文小样本描述，不能外推完整范围。', strength: 'weak', used_by: [], created_at: at },
  ]
  const evidenceIndex = version => ({ task_id: taskId, report_version: version, snapshot_id: `s5-snapshot-${version}`, items: [{ reader_ref: 'E01', evidence_id: 's5-evidence-old', source_title: `第 ${version} 版固定证据`, source_type: 'repo_file', source_uri: `https://example.invalid/snapshot-${version}`, locator: 'README.md:10', strength: 'medium', relationship: 'support', excerpt: `历史第 ${version} 版专属证据；${paragraph}`, captured_at: at, affected_section_keys: ['conclusion', 'problem_framing'], affected_claim_ids: [claim.id], artifact_references: [], artifact_provenance: [], also_used_in_report_versions: [1, 2] }], unresolved_references: [{ evidence_id: 's5-evidence-missing', reader_ref: 'E02', affected_section_keys: ['gaps_and_contradictions'], artifact_references: [], availability: 'historical_unverifiable' }], prior_versions: version === 2 ? [1] : [], later_versions: version === 1 ? [2] : [] })
  const sectionKeys = ['conclusion', 'problem_framing', 'research_landscape', 'method_comparison', 'gaps_and_contradictions', 'experiment_plan', 'decision_path', 'limitations_and_references']
  const sectionTitles = ['结论与范围', '问题界定', '研究现状', '方法比较', '缺口与矛盾', '实验计划', '决策路径', '限制与参考']
  const snapshot = version => ({ ...structuredClone(state.data.snapshot), reader_contract_version: controls.readerContract, id: `s5-snapshot-${version}`, task_id: taskId, version, quality_evaluation_id: `s5-quality-${version}`, artifact_references: Object.values(artifacts).map(items => items.filter(item => item.version <= version).at(-1)).map(item => ({ artifact_type: item.artifact_type, artifact_id: item.id, version: item.version })), sections: sectionKeys.map((key, index) => ({ key, title: sectionTitles[index], markdown: `## ${sectionTitles[index]}\n\n${index === 0 ? '当前结构化结论：本例仅支持固定条件下的核对建议。\n\n' : ''}${Array.from({ length: 6 }, () => paragraph).join('\n\n')}\n\n参考 [E01]。`, primary_artifact_type: key === 'gaps_and_contradictions' ? 'evidence_map' : 'decision_memo', claims: [claim], evidence_ids: ['s5-evidence-old'], cited_evidence: [{ ref: 'E01', evidence_id: 's5-evidence-old' }], warnings: index === 4 ? ['尚未取得运行日志'] : [] })), pending_warnings: controls.quality === 'supported' ? [] : ['尚未取得运行日志'], dependency_warnings: [], reader_ready: controls.quality !== 'fallback', narrative_workflow_version: 'reader-v1', conclusion_status: controls.quality === 'fallback' ? null : controls.quality, reading_time_minutes: 8, output_language: 'zh', publication_level: controls.quality === 'supported' ? 'reader_ready' : controls.quality === 'conditional' || controls.boundedConfirm ? 'reader_ready_with_gaps' : 'blocked', gap_summary: { ledger_version: 'fixture-v1', claims: 2, supported: controls.quality === 'supported' ? 2 : 1, contradicted: 0, insufficient: controls.quality === 'supported' ? 0 : 1, critical_not_supported: controls.quality === 'insufficient' && !controls.boundedConfirm ? 1 : 0, unverified_links: 0, gaps: controls.quality === 'supported' ? [] : [{ claim_key: claim.id, section_key: 'gaps_and_contradictions', sentence_id: 'gap-1', verdict: 'insufficient' }] }, status: controls.quality === 'insufficient' && !controls.boundedConfirm ? 'blocked' : 'draft', supersedes_id: version > 1 ? `s5-snapshot-${version - 1}` : null })
  const dimensions = ['reproducibility', 'documentation', 'research_value', 'engineering_fit', 'extensibility']
  const weights = Object.fromEntries(dimensions.map(key => [key, 0.2]))
  const repoUrls = ['https://github.com/fixture/search-a', 'https://github.com/fixture/search-b']
  const comparison = { id: 's5-comparison', task_id: taskId, repo_urls: repoUrls, dimensions, weights, scores: repoUrls.flatMap((repo_url, index) => dimensions.map(dimension => ({ dimension, repo_url, score: 0.6 + index * 0.1, rationale: paragraph, evidence_ids: ['s5-evidence-current'], label: 'inference' }))), rankings: repoUrls.map((repo_url, index) => ({ repo_url, repo_name: `方案 ${index === 0 ? 'A' : 'B'}`, weighted_total: 0.6 + index * 0.1, per_dimension: Object.fromEntries(dimensions.map(key => [key, 0.6 + index * 0.1])) })).sort((a, b) => b.weighted_total - a.weighted_total), recommendation: '应结合输入范围与资源条件决定后续验证对象。', limitations: ['排名只是当前权重下的排序，不是完整复现结论。'], recommendation_evidence_ids: ['s5-evidence-current'], generated_at: at }
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  const failure = (route, status) => json(route, status === 422 ? { detail: [{ loc: ['body', 'feedback'], type: 'value_error', msg: 'Invalid feedback' }] } : status === 409 ? state.data.errors.conflict.body : state.data.errors.unavailable.body, status)
  await page.route('**/api/tasks/s5-report/**', async route => {
    const request = route.request(), url = new URL(request.url()), resource = url.pathname.slice('/api/tasks/s5-report/'.length)
    if (request.method() === 'GET') {
      reads.push(`${resource}${url.search}`)
      if (controls.read !== 200) return failure(route, controls.read)
      if (resource === 'evidence') return controls.evidenceRead === 200 ? json(route, evidence) : failure(route, controls.evidenceRead)
      if (resource === 'repos') return json(route, [])
      if (resource === 'comparison') return json(route, comparison)
      if (resource === 'artifacts') return json(route, Object.values(artifacts).map(versions => summary(versions.at(-1))))
      const artifactMatch = resource.match(/^artifacts\/([^/]+)(\/versions)?$/)
      if (artifactMatch && artifacts[artifactMatch[1]]) return json(route, artifactMatch[2] ? artifacts[artifactMatch[1]].map(summary).reverse() : artifacts[artifactMatch[1]][Number(url.searchParams.get('version') ?? artifacts[artifactMatch[1]].length) - 1])
      if (resource === 'report/versions') return json(route, Array.from({ length: controls.latestVersion }, (_, index) => controls.latestVersion - index).map(version => ({ id: `s5-snapshot-${version}`, task_id: taskId, version, status: 'draft', aggregate_score: 80, created_at: at })))
      const versionMatch = resource.match(/^report\/versions\/(\d+)(\/evidence-index)?$/)
      if (versionMatch) return json(route, versionMatch[2] ? evidenceIndex(Number(versionMatch[1])) : snapshot(Number(versionMatch[1])))
      if (resource === 'report/quality') return json(route, { id: `s5-quality-${controls.latestVersion}`, snapshot_id: `s5-snapshot-${controls.latestVersion}`, task_id: taskId, evaluator_version: 'fixture', deterministic_gate_passed: controls.quality === 'supported' || controls.boundedConfirm, dimensions: [], aggregate_score: 80, blocking_issues: controls.quality === 'insufficient' && !controls.boundedConfirm ? [{ code: 'MISSING_RUN', message: '关键结论缺少运行证据', blocking: true, artifact_type: 'decision_memo', claim_id: claim.id, evidence_id: null }] : [], non_blocking_issues: [], evaluator_warnings: [], created_at: at })
      return route.fallback()
    }
    const body = request.postData() ? request.postDataJSON() : null
    state.writes.push({ path: url.pathname, method: request.method(), body })
    if (resource === 'export') return route.fulfill({ status: 200, contentType: 'text/markdown; charset=utf-8', body: `# 离线报告版本 ${url.searchParams.get('version')}\n\n${paragraph}\n` })
    if (resource === 'comparison') {
      if (controls.comparisonWrite !== 200) return failure(route, controls.comparisonWrite)
      comparison.weights = body.weights
      return json(route, comparison)
    }
    if (resource === 'report/regeneration-plans') {
      if (controls.preview === 'notReceived') return route.abort('timedout')
      if (typeof controls.preview === 'number' && controls.preview !== 200) return failure(route, controls.preview)
      const prior = previewRequests.get(body.idempotency_key)
      if (prior && prior.body !== JSON.stringify(body)) return failure(route, 409)
      let plan = prior?.plan
      if (!plan) {
        if (body.target_kind === 'artifact' && body.artifact_base_version !== artifacts[body.target_key]?.at(-1)?.version) return failure(route, 409)
        const index = regenerationPlans.size + 1
        const rewrite = body.target_kind === 'section' ? [body.target_key] : [...sectionKeys]
        const revalidate = body.target_kind === 'section' ? ['method_comparison'].filter(key => !rewrite.includes(key)) : []
        const owner = body.target_kind === 'artifact' ? body.target_key : body.target_key === 'gaps_and_contradictions' ? 'evidence_map' : 'decision_memo'
        plan = { id: `s5-regeneration-plan-${index}`, task_id: taskId, base_snapshot_version: body.base_version, base_artifact_version: body.artifact_base_version ?? null, contract_fingerprint: `fixture-contract-${body.base_version}`, target_kind: body.target_kind, target_key: body.target_key, feedback_id: body.idempotency_key, feedback_category: body.feedback_category ?? null, owner_artifact_type: owner, artifact_types_to_rebuild: [owner], changed_support_ids: [], rewrite_sections: rewrite, revalidate_sections: revalidate, reuse_sections: sectionKeys.filter(key => !rewrite.includes(key) && !revalidate.includes(key)), proposed_budget: { max_logical_calls: 18, max_transport_attempts: 36, max_wall_seconds: 480 }, fingerprint: `sha256:${index.toString(16).padStart(64, '0')}`, status: 'proposed', claimed_idempotency_key: null }
        regenerationPlans.set(plan.id, { plan, feedback: body.feedback })
        previewRequests.set(body.idempotency_key, { body: JSON.stringify(body), plan })
      }
      return controls.preview === 'lost' ? route.abort('connectionreset') : json(route, plan)
    }
    const approval = resource.match(/^report\/regeneration-plans\/([^/]+)\/approve$/)
    if (approval) {
      if (controls.previewApprove === 'notReceived') return route.abort('timedout')
      if (typeof controls.previewApprove === 'number' && controls.previewApprove !== 200) return failure(route, controls.previewApprove)
      const saved = regenerationPlans.get(approval[1])
      if (!saved || body.expected_fingerprint !== saved.plan.fingerprint || Object.entries(saved.plan.proposed_budget).some(([key, value]) => body.approved_budget?.[key] !== value)) return failure(route, 409)
      saved.plan.status = 'approved'
      return controls.previewApprove === 'lost' ? route.abort('connectionreset') : json(route, saved.plan)
    }
    if (resource.endsWith('/regenerate')) {
      if (controls.regenerateReview) return json(route, { error: 'GENERATION_NEEDS_REVIEW', detail: 'prior generation did not complete', next_action: 'Inspect the prior generation before starting another paid attempt.' }, 409)
      const outcome = controls.regenerate
      if (controls.regenerate === 'notReceived') return route.abort('timedout')
      if (typeof controls.regenerate === 'number' && controls.regenerate !== 200) return failure(route, controls.regenerate)
      const key = `${resource}:${body.idempotency_key}`
      const prior = regenerations.get(key)
      if (prior && prior.body !== JSON.stringify(body)) return failure(route, 409)
      let result = prior?.result
      if (!result) {
        let claimedPlan
        if (controls.readerContract === 'reader-support-v2' || body.approved_regeneration_plan_id) {
          const saved = regenerationPlans.get(body.approved_regeneration_plan_id)
          const kind = resource.startsWith('artifacts/') ? 'artifact' : 'section'
          const target = resource.split('/')[kind === 'artifact' ? 1 : 2]
          if (!saved || saved.plan.status !== 'approved' || saved.plan.fingerprint !== body.expected_plan_fingerprint || saved.plan.base_snapshot_version !== controls.latestVersion || saved.plan.target_kind !== kind || saved.plan.target_key !== target || (kind === 'artifact' && saved.plan.base_artifact_version !== body.base_version) || saved.feedback !== body.feedback) return failure(route, 409)
          claimedPlan = saved.plan
        }
        const artifactType = resource.startsWith('artifacts/') ? resource.split('/')[1] : resource.includes('gaps_and_contradictions') ? 'evidence_map' : 'decision_memo'
        const versions = artifacts[artifactType]
        const expectedBase = resource.startsWith('artifacts/') ? versions.at(-1).version : controls.latestVersion
        if (body.base_version !== expectedBase) return failure(route, 409)
        if (claimedPlan) { claimedPlan.status = 'claimed'; claimedPlan.claimed_idempotency_key = body.idempotency_key }
        const nextArtifact = { ...structuredClone(versions.at(-1)), id: `s5-${artifactType}-${versions.length + 1}`, version: versions.length + 1, supersedes_id: versions.at(-1).id }
        versions.push(nextArtifact)
        const version = ++controls.latestVersion
        result = { artifact: nextArtifact, snapshot: { id: `s5-snapshot-${version}`, task_id: taskId, version, status: 'draft', aggregate_score: 80, created_at: at }, evaluation: { id: `s5-quality-${version}`, snapshot_id: `s5-snapshot-${version}`, evaluator_version: 'fixture', aggregate_score: 80, is_blocked: false, blocking_issue_codes: [] }, feedback_id: `s5-feedback-${version}` }
        regenerations.set(key, { body: JSON.stringify(body), result })
        if (body.approved_regeneration_plan_id) regenerationPlans.get(body.approved_regeneration_plan_id).plan.status = 'completed'
      }
      if (outcome === 'delayed' || outcome === 'delayedLost') {
        await new Promise(resolve => { controls.releaseRegenerate = resolve; controls.onRegenerateAccepted?.() })
      }
      return outcome === 'lost' || outcome === 'delayedLost' ? route.abort('connectionreset') : json(route, result)
    }
    if (resource === 'confirm-report') return controls.confirm === 200 ? json(route, { task_id: taskId, status: 'DONE' }) : failure(route, controls.confirm)
    state.unmatched.push(`${request.method()} ${url.pathname}`)
    return failure(route, 503)
  })
  return { controls, reads, artifacts, evidence, evidenceIndex, snapshot, comparison, paragraph, sectionKeys, sectionTitles, regenerationPlans }
}
