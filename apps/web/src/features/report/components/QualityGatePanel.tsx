import { AlertTriangle, ExternalLink } from 'lucide-react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { ARTIFACT_PRESENTATIONS } from '@/features/research-artifacts/artifactPresentation'
import type { QualityDimension, QualityIssue, ReportEvidenceIndexItem, ReportQualityEvaluation } from '@/types'

const DIMENSION_LABELS: Record<QualityDimension, string> = {
  research_question_coverage: '研究问题覆盖',
  claim_evidence_support: '论断证据支持',
  cross_source_synthesis: '跨来源综合',
  uncertainty_contradiction_handling: '不确定性与矛盾处理',
  experiment_actionability: '实验可执行性',
  source_quality_provenance: '来源质量与溯源',
}

function issueLinks(taskId: string, reportVersion: number, issue: QualityIssue, evidenceById: Map<string, ReportEvidenceIndexItem>) {
  const evidence = issue.evidence_id ? evidenceById.get(issue.evidence_id) : undefined
  const evidenceParams = issue.evidence_id ? new URLSearchParams({
    reportVersion: String(reportVersion),
    evidence: issue.evidence_id,
    ...(evidence ? { relationship: evidence.relationship } : {}),
  }) : undefined
  return <div className="mt-2 flex flex-wrap gap-3 text-xs">
    {issue.artifact_type && <Link to={`${routePaths.tasks.section(taskId, 'artifacts')}?${new URLSearchParams({ artifact: issue.artifact_type })}`} className="text-blue-800 hover:underline">{ARTIFACT_PRESENTATIONS[issue.artifact_type].label}</Link>}
    {issue.claim_id && <Link to={`${routePaths.tasks.section(taskId, 'evidence')}?${new URLSearchParams({ reportVersion: String(reportVersion), claim: issue.claim_id })}`} className="text-blue-800 hover:underline">查看相关论断</Link>}
    {issue.evidence_id && evidenceParams && <Link to={`${routePaths.tasks.section(taskId, 'evidence')}?${evidenceParams}`} className="inline-flex items-center gap-1 text-blue-800 hover:underline">{evidence ? `证据 ${evidence.reader_ref} · ${evidence.source_title}${evidence.locator ? `（${evidence.locator}）` : ''}` : '查看相关证据'}<ExternalLink className="h-3 w-3" aria-hidden /></Link>}
  </div>
}

export function QualityGatePanel({ taskId, reportVersion = 0, evaluation, evidenceIndex = [] }: { taskId: string; reportVersion?: number; evaluation: ReportQualityEvaluation; evidenceIndex?: ReportEvidenceIndexItem[] }) {
  const evidenceById = new Map(evidenceIndex.map((item) => [item.evidence_id, item]))
  const deterministicPassed = evaluation.deterministic_gate_passed === true
  return (
    <section className="border-t-2 border-blue-700 pt-5" aria-labelledby="quality-gate-title">
      <p className="font-mono text-xs uppercase text-blue-700">QUALITY GATE</p>
      <h2 id="quality-gate-title" className="mt-2 text-lg font-semibold">报告质量门禁</h2>

      {evaluation.blocking_issues.length > 0 && (
        <div className="mt-4 border-l-2 border-red-600 bg-red-50/65 p-4">
          <h3 className="flex items-center gap-2 font-semibold text-red-950"><AlertTriangle className="h-4 w-4" aria-hidden />关键质量问题</h3>
          <ul className="mt-3 space-y-3">{evaluation.blocking_issues.map((issue, issueIndex) => <li key={`${issue.code}-${issueIndex}`} aria-label={issue.code} className="border-t border-red-200 pt-3"><p className="font-mono text-xs text-red-800">{issue.code}</p><p className="mt-1 text-sm text-red-950">{issue.message}</p>{issueLinks(taskId, reportVersion, issue, evidenceById)}</li>)}</ul>
        </div>
      )}

      {(evaluation.non_blocking_issues.length > 0 || evaluation.evaluator_warnings.length > 0) && (
        <div className="mt-4 border-l-2 border-amber-500 bg-amber-50/60 p-4"><h3 className="font-semibold text-amber-950">警告与待复核项</h3><ul className="mt-3 space-y-2 text-sm">{evaluation.non_blocking_issues.map((issue, issueIndex) => <li key={`${issue.code}-${issueIndex}`} aria-label={issue.code}><span className="font-mono text-xs">{issue.code}</span><p>{issue.message}</p>{issueLinks(taskId, reportVersion, issue, evidenceById)}</li>)}{evaluation.evaluator_warnings.map((warning, warningIndex) => <li key={`${warningIndex}-${warning}`}>{warning}</li>)}</ul></div>
      )}

      <div className="mt-5 flex flex-wrap items-end justify-between gap-3 border-y border-[var(--mo-line)] py-4"><div><p className="text-xs text-[var(--mo-ink-muted)]">综合评估</p><p className="mt-1 text-2xl font-semibold">综合分 {evaluation.aggregate_score}</p></div><p className={!deterministicPassed || evaluation.blocking_issues.length > 0 ? 'text-sm font-medium text-red-800' : 'text-sm font-medium text-emerald-800'}>{!deterministicPassed ? '确定性门禁未通过' : evaluation.blocking_issues.length > 0 ? '未通过门禁' : '通过门禁'}</p></div>

      <div className="mt-4 grid gap-3 sm:grid-cols-2">{evaluation.dimensions.map((result) => <article key={result.dimension} data-testid={`quality-dimension-${result.dimension}`} className="border border-[var(--mo-line)] p-3"><div className="flex items-start justify-between gap-3"><h3 className="text-sm font-medium">{DIMENSION_LABELS[result.dimension]}</h3><strong className="font-mono">{result.score}</strong></div>{result.reasons.length > 0 && <ul className="mt-2 list-inside list-disc text-xs text-[var(--mo-ink-muted)]">{result.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}</article>)}</div>
    </section>
  )
}
