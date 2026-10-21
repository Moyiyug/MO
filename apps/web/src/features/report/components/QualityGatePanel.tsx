import { AlertTriangle, ExternalLink } from 'lucide-react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { Button } from '@/components/ui/button'
import { ARTIFACT_PRESENTATIONS } from '@/features/research-artifacts/artifactPresentation'
import { issueCopyFor } from '@/lib/statusCopy'
import { gateVerdict } from '@/lib/uiCopy'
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
    {issue.artifact_type && <Link to={`${routePaths.tasks.section(taskId, 'artifacts')}?${new URLSearchParams({ artifact: issue.artifact_type })}`} className="text-m3-on-primary-container hover:underline">{ARTIFACT_PRESENTATIONS[issue.artifact_type].label}</Link>}
    {issue.claim_id && <Link to={`${routePaths.tasks.section(taskId, 'evidence')}?${new URLSearchParams({ reportVersion: String(reportVersion), claim: issue.claim_id })}`} className="text-m3-on-primary-container hover:underline">查看相关论断</Link>}
    {issue.evidence_id && evidenceParams && <Link to={`${routePaths.tasks.section(taskId, 'evidence')}?${evidenceParams}`} className="inline-flex items-center gap-1 text-m3-on-primary-container hover:underline">{evidence ? `证据 ${evidence.reader_ref} · ${evidence.source_title}${evidence.locator ? `（${evidence.locator}）` : ''}` : '查看相关证据'}<ExternalLink className="h-3 w-3" aria-hidden /></Link>}
  </div>
}

function IssueItem({ taskId, reportVersion, issue, evidenceById, onRecheck, recheckPending }: {
  taskId: string
  reportVersion: number
  issue: QualityIssue
  evidenceById: Map<string, ReportEvidenceIndexItem>
  onRecheck?: () => void
  recheckPending?: boolean
}) {
  const copy = issueCopyFor(issue.code)
  return <>
    <p className="font-medium">{copy.title}</p>
    <p className="text-sm">{copy.impact}</p>
    <p className="text-sm">下一步：{copy.next}</p>
    {copy.nextKind === 'recheck' && onRecheck ? <Button type="button" size="sm" variant="outline" disabled={recheckPending} onClick={onRecheck}>按最新规则复检</Button> : null}
    {issueLinks(taskId, reportVersion, issue, evidenceById)}
    <details className="mo-gate-tech"><summary>技术详情</summary><p className="font-mono text-xs">{issue.code}</p><p className="text-xs">{issue.message}</p></details>
  </>
}

export function QualityGatePanel({ taskId, reportVersion = 0, evaluation, evidenceIndex = [], onRecheck, recheckPending = false }: {
  taskId: string
  reportVersion?: number
  evaluation: ReportQualityEvaluation
  evidenceIndex?: ReportEvidenceIndexItem[]
  onRecheck?: () => void
  recheckPending?: boolean
}) {
  const evidenceById = new Map(evidenceIndex.map((item) => [item.evidence_id, item]))
  const deterministicPassed = evaluation.deterministic_gate_passed === true
  const blockerCount = evaluation.blocking_issues.length
  const warningCount = evaluation.non_blocking_issues.length + evaluation.evaluator_warnings.length
  const tone = blockerCount > 0 || !deterministicPassed ? 'red' : warningCount > 0 ? 'amber' : 'green'
  return (
    <section className="m3-panel p-5" aria-labelledby="quality-gate-title">
      <h2 id="quality-gate-title" className="m3-side-title">报告质量门禁</h2>
      <p className="mo-gate-verdict" role="status" data-tone={tone}>{gateVerdict(evaluation)}</p>

      {evaluation.blocking_issues.length > 0 && (
        <div className="mt-4 rounded-2xl bg-m3-error-surface p-4">
          <h3 className="flex items-center gap-2 font-semibold text-m3-on-error-container"><AlertTriangle className="h-4 w-4" aria-hidden />关键质量问题</h3>
          <ul className="mt-3 space-y-3">{evaluation.blocking_issues.map((issue, issueIndex) => <li key={`${issue.code}-${issueIndex}`} aria-label={issue.code} className="border-t border-m3-error-line/70 pt-3 first:border-t-0 first:pt-0"><IssueItem taskId={taskId} reportVersion={reportVersion} issue={issue} evidenceById={evidenceById} onRecheck={onRecheck} recheckPending={recheckPending} /></li>)}</ul>
        </div>
      )}

      {(evaluation.non_blocking_issues.length > 0 || evaluation.evaluator_warnings.length > 0) && (
        <div className="mt-4 rounded-2xl bg-m3-warn-surface p-4"><h3 className="font-semibold text-m3-on-warn">警告与待复核项</h3><ul className="mt-3 space-y-2 text-sm">{evaluation.non_blocking_issues.map((issue, issueIndex) => <li key={`${issue.code}-${issueIndex}`} aria-label={issue.code}><IssueItem taskId={taskId} reportVersion={reportVersion} issue={issue} evidenceById={evidenceById} onRecheck={onRecheck} recheckPending={recheckPending} /></li>)}{evaluation.evaluator_warnings.map((warning, warningIndex) => <li key={`${warningIndex}-${warning}`}>{warning}</li>)}</ul></div>
      )}

      <details className="mo-gate-detail">
        <summary>质量详情（六个维度）</summary>
        <div className="mt-5 flex flex-wrap items-end justify-between gap-3 rounded-2xl bg-m3-surface-container-low px-4 py-3"><div><p className="text-xs text-[var(--mo-ink-muted)]">综合评估</p><p className="m3-brand-font mt-1 text-2xl font-medium">综合分 {evaluation.aggregate_score}</p></div><p className={!deterministicPassed || evaluation.blocking_issues.length > 0 ? 'text-sm font-medium text-m3-on-error-container' : 'text-sm font-medium text-m3-on-ok'}>{!deterministicPassed ? '确定性门禁未通过' : evaluation.blocking_issues.length > 0 ? '未通过门禁' : '通过门禁'}</p>{!deterministicPassed && <span className="text-xs">自动检查未全部通过</span>}</div>
        <div className="mt-4 grid gap-3 sm:grid-cols-2">{evaluation.dimensions.map((result) => <article key={result.dimension} data-testid={`quality-dimension-${result.dimension}`} className="m3-sheet-card"><div className="flex items-start justify-between gap-3"><h3 className="text-sm font-medium">{DIMENSION_LABELS[result.dimension]}</h3><strong className="m3-brand-font font-semibold tabular-nums">{result.score}</strong></div>{result.reasons.length > 0 && <ul className="mt-2 list-inside list-disc text-xs text-[var(--mo-ink-muted)]">{result.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}</article>)}</div>
      </details>
    </section>
  )
}
