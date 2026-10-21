import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { FileText } from 'lucide-react'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { useComparison, useRecomputeWeights } from '@/api/comparison'
import { useEvidence } from '@/api/evidence'
import { useTask } from '@/api/tasks'
import { ClaimLabel } from '@/components/common/ClaimLabel'
import { DataTable } from '@/components/common/DataTable'
import { QueryState } from '@/components/common/QueryState'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { MetricChip } from '@/components/common/visual'
import { Button } from '@/components/ui/button'
import { COMPARISON_DIMENSION_COPY } from '@/lib/uiCopy'
import type { DimensionScore, EvidenceItem } from '@/types'

import { BAND_TEXT, bandOf, leaders, verdictSentence } from './comparisonModel'

function evidencePath(taskId: string, evidenceId: string): string {
  return `${routePaths.tasks.section(taskId, 'evidence')}?${new URLSearchParams({ evidence: evidenceId }).toString()}`
}

const STRENGTH_COPY: Record<string, string> = { strong: '强', medium: '中', weak: '弱' }

function evidenceTitle(item: EvidenceItem | undefined): string {
  if (!item) return '证据'
  const uri = item.source_uri.replace(/^https?:\/\/(www\.)?/, '').replace(/^repo:/, '')
  const strength = STRENGTH_COPY[item.strength] ?? item.strength
  return `${uri}${item.locator ? ` · ${item.locator}` : ''} · 证据强度${strength}`
}

/** 证据只显示「来源 n」小链接，悬停看出处；不暴露内部 hash id。 */
function EvidenceLinks({ taskId, ids, evidence }: { taskId: string; ids: string[]; evidence: EvidenceItem[] }) {
  const byId = new Map(evidence.map((item) => [item.id, item]))
  if (ids.length === 0) return <span className="m3-badge m3-badge--wait">暂无证据</span>
  return <span className="mo-source-links">{ids.map((id, index) => {
    const item = byId.get(id)
    return <Link key={id} to={evidencePath(taskId, id)} title={evidenceTitle(item)} aria-label={`来源 ${index + 1}：${evidenceTitle(item)}`} className="mo-source-link">
      来源 {index + 1}
    </Link>
  })}</span>
}

function mostlyChinese(text: string): boolean {
  const han = text.match(/[\u4e00-\u9fff]/g)?.length ?? 0
  const latin = text.match(/[A-Za-z]/g)?.length ?? 0
  return han >= latin / 3
}

export function ComparisonView({ taskId }: { taskId: string }) {
  const taskQuery = useTask(taskId)
  const canShow = taskQuery.data?.status === 'REPORT_DRAFT' || taskQuery.data?.status === 'REVIEW_REQUIRED' || taskQuery.data?.status === 'DONE'
  const comparisonQuery = useComparison(taskId, canShow)
  const evidenceQuery = useEvidence(taskId, canShow)
  const recompute = useRecomputeWeights()
  const [weightDrafts, setWeightDrafts] = useState<Record<string, string>>({})
  const matrix = comparisonQuery.data
  const activeWeights = useMemo(() => Object.fromEntries(
    Object.entries(matrix?.weights ?? {}).map(([key, value]) => [
      key,
      Number(Object.hasOwn(weightDrafts, key) ? weightDrafts[key] : value),
    ]),
  ), [matrix?.weights, weightDrafts])
  const weightSum = Object.values(activeWeights).reduce((sum, value) => sum + (Number.isFinite(value) ? value : 0), 0)
  const weightIsValid = Math.abs(weightSum - 1) <= 0.01 && Object.values(activeWeights).every((value) => Number.isFinite(value) && value >= 0 && value <= 1)
  const scoresByRepo = useMemo(() => {
    const result = new Map<string, DimensionScore[]>()
    for (const score of matrix?.scores ?? []) {
      const scores = result.get(score.repo_url) ?? []
      scores.push(score)
      result.set(score.repo_url, scores)
    }
    return result
  }, [matrix])

  const applyWeights = async () => {
    if (!weightIsValid) return
    try {
      await recompute.mutateAsync({ taskId, payload: { weights: activeWeights } })
      toast.success('权重已重算')
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '重算失败')
    }
  }

  return (
    <QueryState
      isLoading={taskQuery.isLoading || comparisonQuery.isLoading}
      isError={taskQuery.isError || comparisonQuery.isError}
      error={taskQuery.error ?? comparisonQuery.error}
      onRetry={() => { void taskQuery.refetch(); void comparisonQuery.refetch() }}
      isEmpty={!canShow || !matrix}
      emptyTitle="对比尚未生成"
      emptyDescription="对比矩阵将在执行阶段完成后可用。"
      emptyAction={{ label: '查看执行进度', href: routePaths.tasks.section(taskId, 'workflow') }}
    >
      {matrix && (
        <div className="m3-cmp min-w-0">
          <header className="m3-view-head">
            <div className="m3-view-head-row">
              <div>
                <p className="mo-eyebrow">研究对比 · 加权决策</p>
                <h1 className="m3-view-title">研究对比</h1>
                <p className="m3-view-lead">排名是当前权重下的结果；场景取舍、局限与证据比单一总分更重要。</p>
              </div>
              <Button asChild><Link to={routePaths.tasks.section(taskId, 'report')}><FileText aria-hidden="true" />查看报告</Link></Button>
            </div>
          </header>

          <div className="m3-grid-2 m3-grid-2--320">
            <div className="m3-panel m3-cmp-main min-w-0">
              {verdictSentence(matrix.rankings) && <p className="mo-verdict" role="note">{verdictSentence(matrix.rankings)}</p>}

              <section className="m3-cmp-section" aria-labelledby="comparison-ranking-title">
                <div className="m3-cmp-section-head"><h2 id="comparison-ranking-title">加权排名</h2><MetricChip label="方案" value={matrix.rankings.length} tone="blue" /></div>
                <ol className="m3-list m3-cmp-rank">
                  {matrix.rankings.map((ranking, index) => {
                    const top = matrix.rankings[0]?.weighted_total || 1
                    return (
                      <li key={ranking.repo_url} className="m3-list-item">
                        <span className={`m3-lead ${index === 0 ? 'm3-hue-primary' : 'm3-hue-code'}`} aria-hidden="true"><span className="m3-cmp-rank-no">{index + 1}</span></span>
                        <div className="m3-li-text">
                          <h3 className="m3-li-title">{ranking.repo_name}</h3>
                          <p className="m3-li-sub break-all">{ranking.repo_url}</p>
                          <div className="m3-cmp-bar" aria-hidden="true"><span style={{ width: `${Math.max(4, Math.min(100, (ranking.weighted_total / top) * 100))}%` }} /></div>
                        </div>
                        <strong className="m3-cmp-score">{ranking.weighted_total.toFixed(2)}<small>加权总分</small></strong>
                      </li>
                    )
                  })}
                </ol>
              </section>

              <section className="m3-cmp-section">
                <h2>场景与取舍</h2>
                <div className="m3-cmp-tradeoff">
                  <SafeMarkdown markdown={matrix.recommendation.replace(/[（(]\s*https?:\/\/[^)）]+[)）]/g, '')} className="mo-reading" />
                  <div className="mt-2"><EvidenceLinks taskId={taskId} ids={matrix.recommendation_evidence_ids} evidence={evidenceQuery.data ?? []} /></div>
                </div>
              </section>

              <section className="m3-cmp-section"><h2>维度对比</h2>
                <DataTable
                  caption="维度对比"
                  columns={matrix.repo_urls.map((url) => ({ id: url, header: url.split('/').pop() }))}
                  rows={matrix.dimensions.map((dimension) => {
                    const dimensionScores = matrix.repo_urls.map((url) => scoresByRepo.get(url)?.find((item) => item.dimension === dimension))
                    const leaderSet = leaders(dimensionScores.map((score) => score?.score ?? Number.NEGATIVE_INFINITY))
                    return {
                      id: dimension,
                      header: COMPARISON_DIMENSION_COPY[dimension]?.label ?? dimension,
                      headerTitle: COMPARISON_DIMENSION_COPY[dimension]?.description,
                      cells: dimensionScores.map((score, repoIndex) => score ? {
                        conclusion: BAND_TEXT[bandOf(score.score)],
                        badge: <strong className="mo-num mo-score">{score.score.toFixed(2)}</strong>,
                        highlight: leaderSet.has(repoIndex),
                        extra: <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
                          <ClaimLabel label={score.label} />
                          <EvidenceLinks taskId={taskId} ids={score.evidence_ids} evidence={evidenceQuery.data ?? []} />
                        </span>,
                        detail: <p>{score.rationale}</p>,
                        detailLabel: mostlyChinese(score.rationale) ? '评分理由' : '评分理由（英文原文）',
                      } : null),
                    }
                  })}
                />
              </section>

              <section className="m3-cmp-section"><h2>局限与不确定性</h2>
                <div className="m3-cmp-limits">{matrix.limitations.length === 0 ? <p className="text-sm">局限尚未明确记录。</p> : <ul>{matrix.limitations.map((item) => <li key={item}>{item}</li>)}</ul>}</div>
              </section>
            </div>

            <aside className="m3-panel m3-cmp-side" aria-labelledby="comparison-weights-title">
              <h2 id="comparison-weights-title" className="m3-side-title">权重编辑</h2>
              <p className="m3-view-lead">调整各维度占比后重算排名。</p>
              <p className="m3-cmp-sum"><span className={weightIsValid ? 'm3-badge m3-badge--ok' : 'm3-badge m3-badge--bad'}>权重总和 {weightSum.toFixed(2)}</span></p>
              <div className="m3-cmp-weights">{Object.entries(matrix.weights).map(([key, original]) => (
                <div key={key} className="m3-field">
                  <label htmlFor={`weight-${key}`}>{COMPARISON_DIMENSION_COPY[key]?.label ?? key}</label>
                  <input id={`weight-${key}`} type="number" min="0" max="1" step="0.05" aria-label={`权重 ${key}`} value={Object.hasOwn(weightDrafts, key) ? weightDrafts[key] : String(original)} onChange={(event) => setWeightDrafts((current) => ({ ...current, [key]: event.target.value }))} />
                </div>
              ))}</div>
              <Button type="button" className="mt-5 w-full" disabled={!weightIsValid || recompute.isPending} onClick={() => void applyWeights()}>应用权重</Button>
              <p className="m3-side-note">总和必须等于 1.00，才会向服务端提交重算。</p>
            </aside>
          </div>
        </div>
      )}
    </QueryState>
  )
}
