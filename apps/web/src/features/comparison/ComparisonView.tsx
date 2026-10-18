import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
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
import { Input } from '@/components/ui/input'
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
  if (ids.length === 0) return <span className="text-xs text-amber-800">暂无证据</span>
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
        <div className="mo-page-shell min-w-0 py-6">
          <header className="border-t-2 border-blue-700 pt-5">
            <p className="mo-eyebrow">研究对比 · 加权决策</p>
            <div className="mt-2 flex flex-wrap items-start justify-between gap-4">
              <div><h1 className="text-2xl font-semibold">研究对比</h1><p className="mt-2 max-w-3xl text-sm text-[var(--mo-ink-muted)]">排名是当前权重下的结果；场景取舍、局限与证据比单一总分更重要。</p></div>
              <Button asChild><Link to={routePaths.tasks.section(taskId, 'report')}>查看报告</Link></Button>
            </div>
          </header>

          {verdictSentence(matrix.rankings) && <p className="mo-verdict" role="note">{verdictSentence(matrix.rankings)}</p>}

          <section className="mt-6 border-y border-[var(--mo-line)] py-5" aria-labelledby="comparison-ranking-title">
            <div className="flex flex-wrap items-center justify-between gap-3"><h2 id="comparison-ranking-title" className="text-lg font-semibold">加权排名</h2><MetricChip label="方案" value={matrix.rankings.length} tone="blue" /></div>
            <ol className="mt-4 divide-y divide-[var(--mo-line)]">{matrix.rankings.map((ranking, index) => <li key={ranking.repo_url} className="grid gap-3 py-4 sm:grid-cols-[3rem_minmax(0,1fr)_auto] sm:items-center"><span className="font-mono text-2xl text-blue-700">{String(index + 1).padStart(2, '0')}</span><div><h3 className="font-medium">{ranking.repo_name}</h3><p className="mt-1 break-all text-xs text-[var(--mo-ink-muted)]">{ranking.repo_url}</p></div><strong className="font-mono text-lg">{ranking.weighted_total.toFixed(2)}</strong></li>)}</ol>
          </section>

          <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1fr)_18rem]">
            <div className="min-w-0 space-y-7">
              <section className="border-l-2 border-blue-700 pl-5"><h2 className="text-lg font-semibold">场景与取舍</h2><SafeMarkdown markdown={matrix.recommendation.replace(/[（(]\s*https?:\/\/[^)）]+[)）]/g, '')} className="mo-reading" /><div className="mt-2"><EvidenceLinks taskId={taskId} ids={matrix.recommendation_evidence_ids} evidence={evidenceQuery.data ?? []} /></div></section>

              <section className="border-t border-[var(--mo-line)] pt-5"><h2 className="text-lg font-semibold">维度对比</h2>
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
                        extra: <>
                          <ClaimLabel label={score.label} />
                          <EvidenceLinks taskId={taskId} ids={score.evidence_ids} evidence={evidenceQuery.data ?? []} />
                        </>,
                        detail: <p>{score.rationale}</p>,
                        detailLabel: mostlyChinese(score.rationale) ? '评分理由' : '评分理由（英文原文）',
                      } : null),
                    }
                  })}
                />
              </section>

              <section className="border-l-2 border-amber-500 pl-5"><h2 className="text-lg font-semibold">局限与不确定性</h2>{matrix.limitations.length === 0 ? <p className="mt-2 text-sm text-amber-800">局限尚未明确记录。</p> : <ul className="mt-3 list-inside list-disc space-y-2 text-sm">{matrix.limitations.map((item) => <li key={item}>{item}</li>)}</ul>}</section>
            </div>

            <aside className="border-l border-blue-200 pl-5"><h2 className="font-semibold">权重编辑</h2><p className="mt-1 text-xs text-[var(--mo-ink-muted)]">调整各维度占比后重算排名。</p><p className={weightIsValid ? 'mt-2 text-sm text-emerald-800' : 'mt-2 text-sm text-red-800'}>权重总和 {weightSum.toFixed(2)}</p><div className="mt-4 space-y-3">{Object.entries(matrix.weights).map(([key, original]) => <label key={key} className="block text-sm"><span>{COMPARISON_DIMENSION_COPY[key]?.label ?? key}</span><Input className="mt-1" type="number" min="0" max="1" step="0.05" aria-label={`权重 ${key}`} value={Object.hasOwn(weightDrafts, key) ? weightDrafts[key] : String(original)} onChange={(event) => setWeightDrafts((current) => ({ ...current, [key]: event.target.value }))} /></label>)}</div><Button type="button" className="mt-4 w-full" disabled={!weightIsValid || recompute.isPending} onClick={() => void applyWeights()}>应用权重</Button><p className="mt-2 text-xs text-[var(--mo-ink-muted)]">总和必须等于 1.00，才会向服务端提交重算。</p></aside>
          </div>
        </div>
      )}
    </QueryState>
  )
}
