import { useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { FileText } from 'lucide-react'
import { MOError } from '@/api/client'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { BasisNavigation } from '@/features/basis/BasisNavigation'
import { Segmented } from '@/components/ui/segmented'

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

export function ComparisonView({ taskId, embedded = false }: { taskId: string; embedded?: boolean }) {
  const [params] = useSearchParams()
  const taskQuery = useTask(taskId)
  const canShow = taskQuery.data?.status === 'REPORT_DRAFT' || taskQuery.data?.status === 'REVIEW_REQUIRED' || taskQuery.data?.status === 'DONE'
  const comparisonQuery = useComparison(taskId, canShow)
  const evidenceQuery = useEvidence(taskId, canShow)
  const recompute = useRecomputeWeights()
  const [weightDrafts, setWeightDrafts] = useState<Record<string, string>>({})
  const [readingMode, setReadingMode] = useState<'option' | 'dimension'>('option')
  const [selectedRepo, setSelectedRepo] = useState('')
  const [selectedDimension, setSelectedDimension] = useState('')
  const [weightIssue, setWeightIssue] = useState<'unknown' | 'conflict' | 'submit-error' | 'success' | null>(null)
  const submitting = useRef(false)
  const matrix = comparisonQuery.data
  const activeWeights = useMemo(() => Object.fromEntries(
    Object.entries(matrix?.weights ?? {}).map(([key, value]) => [
      key,
      Object.hasOwn(weightDrafts, key) && !weightDrafts[key].trim() ? Number.NaN : Number(Object.hasOwn(weightDrafts, key) ? weightDrafts[key] : value),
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
  const readingRepo = matrix?.repo_urls.includes(selectedRepo) ? selectedRepo : matrix?.repo_urls[0]
  const readingDimension = matrix?.dimensions.includes(selectedDimension) ? selectedDimension : matrix?.dimensions[0]
  const repoName = (url: string) => matrix?.rankings.find((item) => item.repo_url === url)?.repo_name ?? url.split('/').pop() ?? url

  const applyWeights = async () => {
    if (!weightIsValid || submitting.current) return
    submitting.current = true
    setWeightIssue(null)
    try {
      await recompute.mutateAsync({ taskId, payload: { weights: activeWeights } })
      setWeightIssue('success')
    } catch (error) {
      setWeightIssue(error instanceof MOError && error.status > 0 && error.status < 500 ? error.status === 409 ? 'conflict' : 'submit-error' : 'unknown')
    } finally {
      submitting.current = false
    }
  }

  return (
    <>
    {!embedded && <BasisNavigation taskId={taskId} active="comparison" />}
    <QueryState
      isLoading={taskQuery.isLoading || comparisonQuery.isLoading}
      isError={taskQuery.isError || comparisonQuery.isError}
      error={taskQuery.error ?? comparisonQuery.error}
      hasData={Boolean(taskQuery.data && matrix)}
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
                <h1 className="m3-view-title">研究对比</h1>
                <p className="m3-view-lead">排名是当前权重下的结果；场景取舍、局限与证据比单一总分更重要。</p>
                {params.has('reportVersion') && <p className="m3-control-text text-m3-on-warn">此页显示当前任务对比，不是历史报告版本的比较快照。返回证据时仍保留原报告版本。</p>}
              </div>
              <Button variant="outline" asChild><Link to={routePaths.tasks.section(taskId, 'report')}><FileText aria-hidden="true" />查看报告</Link></Button>
            </div>
          </header>

          <div className="m3-cmp-layout">
            <div className="m3-panel m3-cmp-main min-w-0">

              <section className="m3-cmp-section m3-cmp-intro" aria-labelledby="comparison-scenario-title">
                <h2 id="comparison-scenario-title">场景与取舍</h2>
                <SafeMarkdown markdown={matrix.recommendation} className="m3-cmp-recommendation" />
                <EvidenceLinks taskId={taskId} ids={matrix.recommendation_evidence_ids} evidence={evidenceQuery.data ?? []} />
                <p className="m3-control-text text-m3-on-surface-variant">排名仅反映当前权重，不代表已批准的强推荐或已验证的复现结果。</p>
                <div className="m3-cmp-limits"><h3>局限与不确定性</h3>{matrix.limitations.length === 0 ? <p>局限尚未明确记录。</p> : <ul>{matrix.limitations.map((item) => <li key={item}>{item}</li>)}</ul>}</div>
              </section>

              <section className="m3-cmp-section" aria-labelledby="comparison-ranking-title">
                <div className="m3-cmp-section-head"><h2 id="comparison-ranking-title">加权排名</h2><MetricChip label="方案" value={matrix.rankings.length} tone="blue" /></div>
                {verdictSentence(matrix.rankings) && <p className="m3-control-text" role="note">{verdictSentence(matrix.rankings)}</p>}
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

              <section className="m3-cmp-section"><h2>维度对比</h2>
                <Segmented ariaLabel="比较阅读方式" value={readingMode} onChange={setReadingMode} options={[{ value: 'option', label: '按方案' }, { value: 'dimension', label: '按维度' }]} />
                <div className="m3-cmp-reader" role="region" aria-label="逐项阅读">
                  {readingMode === 'option' ? <label className="m3-field">阅读方案<select aria-label="阅读方案" value={readingRepo} onChange={(event) => setSelectedRepo(event.target.value)}>{matrix.repo_urls.map((url) => <option key={url} value={url}>{repoName(url)}</option>)}</select></label> : <label className="m3-field">阅读维度<select aria-label="阅读维度" value={readingDimension} onChange={(event) => setSelectedDimension(event.target.value)}>{matrix.dimensions.map((dimension) => <option key={dimension} value={dimension}>{COMPARISON_DIMENSION_COPY[dimension]?.label ?? dimension}</option>)}</select></label>}
                  {(readingMode === 'option' ? matrix.dimensions : matrix.repo_urls).map((key) => {
                    const score = matrix.scores.find((item) => item.repo_url === (readingMode === 'option' ? readingRepo : key) && item.dimension === (readingMode === 'option' ? key : readingDimension))
                    return <article className="m3-cmp-reading-row" key={key}>
                      <h3>{readingMode === 'option' ? COMPARISON_DIMENSION_COPY[key]?.label ?? key : repoName(key)}</h3>
                      {score ? <><div className="flex flex-wrap items-center gap-2"><strong>{score.score.toFixed(2)} · {BAND_TEXT[bandOf(score.score)]}</strong><ClaimLabel label={score.label} /></div><p>{score.rationale}</p><EvidenceLinks taskId={taskId} ids={score.evidence_ids} evidence={evidenceQuery.data ?? []} /></> : <p>本维度尚无评分或证据。</p>}
                    </article>
                  })}
                </div>
                <details className="m3-cmp-full-table"><summary>查看完整比较表</summary>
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
                </details>
              </section>
            </div>

            <details className="m3-cmp-side" aria-labelledby="comparison-weights-title">
              <summary id="comparison-weights-title">权重编辑</summary>
              <p className="m3-view-lead">调整各维度占比后重算排名。</p>
              <p className="m3-cmp-sum"><span className={weightIsValid ? 'm3-badge m3-badge--ok' : 'm3-badge m3-badge--bad'}>权重总和 {weightSum.toFixed(2)}</span></p>
              <div className="m3-cmp-weights">{Object.entries(matrix.weights).map(([key, original]) => (
                <div key={key} className="m3-field">
                  <label htmlFor={`weight-${key}`}>{COMPARISON_DIMENSION_COPY[key]?.label ?? key}</label>
                  <input id={`weight-${key}`} type="number" min="0" max="1" step="0.05" aria-label={`权重 ${key}`} value={Object.hasOwn(weightDrafts, key) ? weightDrafts[key] : String(original)} onChange={(event) => setWeightDrafts((current) => ({ ...current, [key]: event.target.value }))} />
                </div>
              ))}</div>
              {weightIssue && <ActionFeedback state={weightIssue} description={weightIssue === 'success' ? '权重已重算，排名以服务端结果为准。' : weightIssue === 'unknown' ? '暂时无法确认结果。当前输入已保留，请先核对排名。' : '未能应用权重，当前输入已保留。'} action={weightIssue === 'unknown' ? <Button variant="outline" onClick={async () => { const result = await comparisonQuery.refetch(); if (result.isSuccess) setWeightIssue(null) }}>核对排名</Button> : undefined} />}
              <Button type="button" className="mt-5" disabled={!weightIsValid || recompute.isPending || weightIssue === 'unknown'} onClick={() => void applyWeights()}>应用权重</Button>
              <p className="m3-side-note">总和必须等于 1.00，才会向服务端提交重算。</p>
            </details>
          </div>
        </div>
      )}
    </QueryState>
    </>
  )
}
