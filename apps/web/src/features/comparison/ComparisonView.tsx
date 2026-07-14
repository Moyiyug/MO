import { useMemo, useState } from 'react'
import { ExternalLink } from 'lucide-react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { useComparison, useRecomputeWeights } from '@/api/comparison'
import { useEvidence } from '@/api/evidence'
import { useTask } from '@/api/tasks'
import { ClaimLabel } from '@/components/common/ClaimLabel'
import { QueryState } from '@/components/common/QueryState'
import { MetricChip } from '@/components/common/visual'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { COMPARISON_DIMENSION_COPY } from '@/lib/uiCopy'
import type { DimensionScore, EvidenceItem } from '@/types'

function evidencePath(taskId: string, evidenceId: string): string {
  return `${routePaths.tasks.section(taskId, 'evidence')}?${new URLSearchParams({ evidence: evidenceId }).toString()}`
}

function EvidenceLinks({ taskId, ids, evidence }: { taskId: string; ids: string[]; evidence: EvidenceItem[] }) {
  const byId = new Map(evidence.map((item) => [item.id, item]))
  if (ids.length === 0) return <span className="text-xs text-amber-800">暂无证据</span>
  return <div className="flex flex-wrap gap-2">{ids.map((id) => {
    const item = byId.get(id)
    return <Link key={id} to={evidencePath(taskId, id)} className="inline-flex items-center gap-1 border border-blue-200 bg-blue-50 px-2 py-1 font-mono text-xs text-blue-800 hover:border-blue-400">
      {id}{item ? ` · ${item.strength}` : ''}<ExternalLink className="h-3 w-3" aria-hidden />
    </Link>
  })}</div>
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
        <main className="mo-page-shell min-w-0 py-6">
          <header className="border-t-2 border-blue-700 pt-5">
            <p className="font-mono text-xs uppercase text-blue-700">COMPARISON / WEIGHTED DECISION</p>
            <div className="mt-2 flex flex-wrap items-start justify-between gap-4">
              <div><h1 className="text-2xl font-semibold">研究对比</h1><p className="mt-2 max-w-3xl text-sm text-[var(--mo-ink-muted)]">排名是当前权重下的结果；场景取舍、局限与证据比单一总分更重要。</p></div>
              <Button asChild><Link to={routePaths.tasks.section(taskId, 'report')}>查看报告</Link></Button>
            </div>
          </header>

          <section className="mt-6 border-y border-[var(--mo-line)] py-5" aria-labelledby="comparison-ranking-title">
            <div className="flex flex-wrap items-center justify-between gap-3"><h2 id="comparison-ranking-title" className="text-lg font-semibold">加权排名</h2><MetricChip label="方案" value={matrix.rankings.length} tone="blue" /></div>
            <ol className="mt-4 divide-y divide-[var(--mo-line)]">{matrix.rankings.map((ranking, index) => <li key={ranking.repo_url} className="grid gap-3 py-4 sm:grid-cols-[3rem_minmax(0,1fr)_auto] sm:items-center"><span className="font-mono text-2xl text-blue-700">{String(index + 1).padStart(2, '0')}</span><div><h3 className="font-medium">{ranking.repo_name}</h3><p className="mt-1 break-all text-xs text-[var(--mo-ink-muted)]">{ranking.repo_url}</p></div><strong className="font-mono text-lg">{ranking.weighted_total.toFixed(2)}</strong></li>)}</ol>
          </section>

          <div className="mt-6 grid gap-6 xl:grid-cols-[minmax(0,1fr)_18rem]">
            <div className="min-w-0 space-y-7">
              <section className="border-l-2 border-blue-700 pl-5"><p className="font-mono text-xs uppercase text-blue-700">SCENARIO / TRADE-OFF</p><h2 className="mt-2 text-lg font-semibold">场景与取舍</h2><p className="mt-3 text-sm leading-6">{matrix.recommendation}</p><div className="mt-3"><EvidenceLinks taskId={taskId} ids={matrix.recommendation_evidence_ids} evidence={evidenceQuery.data ?? []} /></div></section>

              <section className="border-t border-[var(--mo-line)] pt-5"><h2 className="text-lg font-semibold">维度对比</h2><div className="mt-4 overflow-x-auto"><table className="w-full min-w-[42rem] border-collapse text-sm"><thead><tr className="border-b border-[var(--mo-line)]"><th className="p-3 text-left">维度</th>{matrix.repo_urls.map((url) => <th key={url} className="p-3 text-left">{url.split('/').pop()}</th>)}</tr></thead><tbody>{matrix.dimensions.map((dimension) => <tr key={dimension} className="border-b border-[var(--mo-line)]"><th className="p-3 text-left align-top">{COMPARISON_DIMENSION_COPY[dimension]?.label ?? dimension}</th>{matrix.repo_urls.map((url) => { const score = scoresByRepo.get(url)?.find((item) => item.dimension === dimension); return <td key={url} className="p-3 align-top">{score ? <div><div className="flex items-center gap-2"><strong>{score.score.toFixed(2)}</strong><ClaimLabel label={score.label} /></div><p className="mt-2 text-[var(--mo-ink-muted)]">{score.rationale}</p><div className="mt-2"><EvidenceLinks taskId={taskId} ids={score.evidence_ids} evidence={evidenceQuery.data ?? []} /></div></div> : <span className="text-amber-800">待补充</span>}</td>})}</tr>)}</tbody></table></div></section>

              <section className="border-l-2 border-amber-500 pl-5"><h2 className="text-lg font-semibold">局限与不确定性</h2>{matrix.limitations.length === 0 ? <p className="mt-2 text-sm text-amber-800">局限尚未明确记录。</p> : <ul className="mt-3 list-inside list-disc space-y-2 text-sm">{matrix.limitations.map((item) => <li key={item}>{item}</li>)}</ul>}</section>
            </div>

            <aside className="border-l border-blue-200 pl-5"><p className="font-mono text-xs uppercase text-blue-700">WEIGHT CONTROL</p><h2 className="mt-2 font-semibold">权重编辑</h2><p className={weightIsValid ? 'mt-2 text-sm text-emerald-800' : 'mt-2 text-sm text-red-800'}>权重总和 {weightSum.toFixed(2)}</p><div className="mt-4 space-y-3">{Object.entries(matrix.weights).map(([key, original]) => <label key={key} className="block text-sm"><span>{COMPARISON_DIMENSION_COPY[key]?.label ?? key}</span><Input className="mt-1" type="number" min="0" max="1" step="0.05" aria-label={`权重 ${key}`} value={Object.hasOwn(weightDrafts, key) ? weightDrafts[key] : String(original)} onChange={(event) => setWeightDrafts((current) => ({ ...current, [key]: event.target.value }))} /></label>)}</div><Button type="button" className="mt-4 w-full" disabled={!weightIsValid || recompute.isPending} onClick={() => void applyWeights()}>应用权重</Button><p className="mt-2 text-xs text-[var(--mo-ink-muted)]">总和必须等于 1.00，才会向服务端提交重算。</p></aside>
          </div>
        </main>
      )}
    </QueryState>
  )
}
