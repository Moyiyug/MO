import { useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { useEvidence } from '@/api/evidence'
import { useReportEvidenceIndex } from '@/api/reportV3'
import { QueryState } from '@/components/common/QueryState'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/segmented'
import { BasisNavigation } from '@/features/basis/BasisNavigation'
import type { ArtifactType, EvidenceItem } from '@/types'

import { EvidenceFilterBar } from './components/EvidenceFilterBar'
import { EvidenceList } from './components/EvidenceList'
import { EvidenceRelationshipPanel } from './components/EvidenceRelationshipPanel'
import {
  DEFAULT_EVIDENCE_FILTERS,
  filterEvidence,
  parseEvidenceRouteState,
  type EvidenceFilters,
} from './evidenceFilters'
import type { EvidenceRelationshipIndex } from './evidenceRelationships'
import { useEvidenceRelationships } from './useEvidenceRelationships'

const EMPTY_EVIDENCE_ITEMS: EvidenceItem[] = []

function TechnicalDetails({ evidenceId }: { evidenceId: string }) {
  const [isOpen, setIsOpen] = useState(false)

  return (
    <details
      className="mt-2 text-xs text-m3-on-warn"
      onToggle={(event) => setIsOpen(event.currentTarget.open)}
    >
      <summary className="cursor-pointer">技术详情</summary>
      {isOpen && <p className="mt-2 break-all font-mono">{evidenceId}</p>}
    </details>
  )
}

export function EvidenceView({ taskId, embedded = false }: { taskId: string; embedded?: boolean }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const routeState = useMemo(() => parseEvidenceRouteState(searchParams), [searchParams])
  const invalidReportVersion = searchParams.has('reportVersion') && !routeState.reportVersion
  const [panel, setPanel] = useState<'index' | 'detail'>(routeState.evidenceId ? 'detail' : 'index')
  const detailRef = useRef<HTMLDivElement>(null)
  const [filters, setFilters] = useState<EvidenceFilters>(() => ({
    ...DEFAULT_EVIDENCE_FILTERS,
    claimId: routeState.claimId,
    relationship: routeState.relationship,
  }))
  const evidenceQuery = useEvidence(taskId, !routeState.reportVersion && !invalidReportVersion)
  const reportEvidenceQuery = useReportEvidenceIndex(taskId, routeState.reportVersion)
  const relationshipQuery = useEvidenceRelationships(taskId, !routeState.reportVersion && !invalidReportVersion)
  const targetEvidenceId = routeState.evidenceId
  const evidenceItems = useMemo(() => {
    if (!routeState.reportVersion) return evidenceQuery.data ?? EMPTY_EVIDENCE_ITEMS
    return (reportEvidenceQuery.data?.items ?? []).map((item) => ({
      id: item.evidence_id,
      task_id: taskId,
      source_type: item.source_type,
      source_uri: item.source_uri,
      locator: item.locator,
      quote_or_summary: item.excerpt,
      strength: item.strength,
      material_type: null,
      used_by: [],
      created_at: item.captured_at,
    }))
  }, [evidenceQuery.data, reportEvidenceQuery.data, routeState.reportVersion, taskId])
  const readerItems = useMemo(
    () => Object.fromEntries((routeState.reportVersion ? reportEvidenceQuery.data?.items ?? [] : []).map((item) => [item.evidence_id, item])),
    [reportEvidenceQuery.data, routeState.reportVersion],
  )
  const reportRelationships = useMemo(
    () => Object.fromEntries((reportEvidenceQuery.data?.items ?? []).map((item) => [item.evidence_id, item.relationship])),
    [reportEvidenceQuery.data],
  )
  const exactRelationships = useMemo<EvidenceRelationshipIndex>(() => Object.fromEntries(
    (reportEvidenceQuery.data?.items ?? []).map((item) => [item.evidence_id, {
      evidenceId: item.evidence_id,
      artifacts: item.artifact_references.map((reference) => ({
        artifactType: reference.artifact_type,
        artifactId: reference.artifact_id,
        version: reference.version,
      })),
      claims: [],
      missingClaimIds: [],
    }]),
  ), [reportEvidenceQuery.data])
  const exactClaimIds = useMemo(
    () => Object.fromEntries((reportEvidenceQuery.data?.items ?? []).map((item) => [
      item.evidence_id,
      item.affected_claim_ids,
    ])),
    [reportEvidenceQuery.data],
  )
  const activeRelationships = routeState.reportVersion
    ? exactRelationships
    : relationshipQuery.relationships
  const effectiveFilters = useMemo(() => ({
    ...filters,
    claimId: routeState.claimId,
    relationship: routeState.relationship,
  }), [filters, routeState.claimId, routeState.relationship])

  const updateSearchParams = (changes: Record<string, string | undefined>) => {
    const next = new URLSearchParams(searchParams)
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    if (next.toString() !== searchParams.toString()) setSearchParams(next)
  }
  const handleFiltersChange = (nextFilters: EvidenceFilters) => {
    setFilters(nextFilters)
    updateSearchParams({
      claim: nextFilters.claimId === 'all' ? undefined : nextFilters.claimId,
      relationship: nextFilters.relationship === 'all' ? undefined : nextFilters.relationship,
    })
  }
  const filteredItems = useMemo(
    () => filterEvidence(
      evidenceItems,
      effectiveFilters,
      activeRelationships,
      targetEvidenceId,
      reportRelationships,
      routeState.reportVersion ? exactClaimIds : undefined,
    ),
    [evidenceItems, effectiveFilters, activeRelationships, targetEvidenceId, reportRelationships, routeState.reportVersion, exactClaimIds],
  )
  const selectedEvidenceId = targetEvidenceId
    ? evidenceItems.some((item) => item.id === targetEvidenceId) ? targetEvidenceId : undefined
    : filteredItems[0]?.id
  const selectedEvidence = evidenceItems.find((item) => item.id === selectedEvidenceId)
  useEffect(() => {
    if (panel === 'detail' && window.matchMedia?.('(width < 1100px)').matches) detailRef.current?.focus({ preventScroll: true })
  }, [selectedEvidenceId, panel])
  const selectedRelationship = selectedEvidenceId
    ? activeRelationships[selectedEvidenceId]
    : undefined

  const claimOptions = useMemo(() => {
    if (routeState.reportVersion) {
      return [...new Set(Object.values(exactClaimIds).flat())].map((id) => ({ id, label: id }))
    }
    const byId = new Map<string, string>()
    for (const relationship of Object.values(activeRelationships)) {
      for (const claim of relationship.claims) byId.set(claim.claimId, claim.claim)
    }
    return [...byId].map(([id, label]) => ({ id, label }))
  }, [activeRelationships, exactClaimIds, routeState.reportVersion])
  const artifactOptions = useMemo(() => {
    const types = new Set<ArtifactType>()
    for (const relationship of Object.values(activeRelationships)) {
      for (const artifact of relationship.artifacts) types.add(artifact.artifactType)
    }
    return [...types]
  }, [activeRelationships])
  const weakCount = evidenceItems.filter((item) => item.strength === 'weak').length
  const missingCount = evidenceItems.filter((item) => item.strength === 'missing').length
  const targetOutsideFilters = Boolean(targetEvidenceId && evidenceItems.some((item) => item.id === targetEvidenceId) && !filterEvidence(evidenceItems, effectiveFilters, activeRelationships, undefined, reportRelationships, routeState.reportVersion ? exactClaimIds : undefined).some((item) => item.id === targetEvidenceId))

  return (
    <>
    {!embedded && <BasisNavigation taskId={taskId} active="evidence" />}
    {invalidReportVersion ? <ActionFeedback state="read-error" description="链接中的报告版本无效，未载入当前版本证据。" /> : <>
    <header className="m3-view-head"><h1 className="m3-page-title">证据工作台</h1><p className="m3-control-text text-m3-on-surface-variant">{routeState.reportVersion ? `报告版本 ${routeState.reportVersion} 的冻结证据 · 不混入后续来源` : '当前任务的来源与论断关系'}。选择证据后阅读原文与引用位置。</p></header>
    <QueryState
      isLoading={routeState.reportVersion ? reportEvidenceQuery.isLoading : evidenceQuery.isLoading}
      isError={routeState.reportVersion ? reportEvidenceQuery.isError : evidenceQuery.isError}
      error={routeState.reportVersion ? reportEvidenceQuery.error : evidenceQuery.error}
      hasData={routeState.reportVersion ? Boolean(reportEvidenceQuery.data) : Boolean(evidenceQuery.data)}
      onRetry={() => {
        if (routeState.reportVersion) void reportEvidenceQuery.refetch()
        else void evidenceQuery.refetch()
      }}
      isEmpty={!targetEvidenceId && evidenceItems.length === 0 && (reportEvidenceQuery.data?.unresolved_references?.length ?? 0) === 0}
      emptyTitle="尚无证据"
      emptyDescription="工作流产生的仓库、论文、Web、运行日志与用户确认证据会在此统一索引。"
    >
      {(reportEvidenceQuery.data?.unresolved_references?.length ?? 0) > 0 && routeState.reportVersion && (
        <p className="mo-page-shell py-4 text-sm text-m3-on-warn" role="status">
          该版本有证据内容无法核实
        </p>
      )}
      {(evidenceItems.length > 0 || targetEvidenceId) && (
        <>
        <div className="m3-evi-panel-switch"><Segmented ariaLabel="证据工作区面板" value={panel} onChange={setPanel} options={[{ value: 'index', label: '证据索引' }, { value: 'detail', label: '证据详情' }]} /></div>
        <div className="m3-grid-2 m3-grid-2--400 m3-evi min-w-0" data-evidence-panel={panel}>
          <div className="m3-panel m3-evi-main min-w-0">
          <EvidenceFilterBar filters={effectiveFilters} claimOptions={claimOptions} artifactOptions={artifactOptions} onChange={handleFiltersChange} />
          {targetOutsideFilters && <p className="m3-control-text text-m3-on-surface-variant" role="status">链接目标不符合当前筛选，已单独保留便于定位。</p>}

          <div className="m3-stats m3-evi-stats" aria-label="证据统计">
            <div className="m3-stat m3-stat--primary"><b>{filteredItems.length}</b><small>当前结果</small></div>
            <div className="m3-stat"><b>{evidenceItems.length}</b><small>全部证据</small></div>
            <div className="m3-stat" data-tone={weakCount > 0 ? 'wait' : undefined}><b>{weakCount}</b><small>弱证据</small></div>
            <div className="m3-stat" data-tone={missingCount > 0 ? 'bad' : undefined}><b>{missingCount}</b><small>缺失证据</small></div>
          </div>

          {routeState.reportVersion && reportEvidenceQuery.data && reportEvidenceQuery.data.later_versions.length > 0 && (
            <div className="m3-notice m3-evi-notice">
              正在查看报告 v{routeState.reportVersion} 的历史证据
            </div>
          )}

          {targetEvidenceId && !selectedEvidence && (
            <div className="m3-notice m3-notice--warn m3-evi-notice">
              <p>链接指向的证据当前不存在，其他证据仍可浏览。</p>
              <Button variant="outline" onClick={() => updateSearchParams({ evidence: undefined })}>清除链接目标</Button>
              <TechnicalDetails key={targetEvidenceId} evidenceId={targetEvidenceId} />
            </div>
          )}

            <section className="min-w-0 m3-evi-results" aria-labelledby="evidence-results-title">
              <div className="m3-evi-results-head">
                <h2 id="evidence-results-title" className="m3-side-title">证据索引</h2>
                {!routeState.reportVersion && relationshipQuery.isLoading && <span className="m3-li-sub">正在对齐产物关系…</span>}
              </div>
              <EvidenceList
                items={filteredItems}
                selectedEvidenceId={selectedEvidenceId}
                targetEvidenceId={targetEvidenceId}
                readerItems={readerItems}
                evidenceNumbers={Object.fromEntries(evidenceItems.map((item, index) => [item.id, `E-${String(index + 1).padStart(2, '0')}`]))}
                onSelect={(evidenceId) => { updateSearchParams({ evidence: evidenceId }); setPanel('detail') }}
              />
            </section>
          </div>

            <div ref={detailRef} tabIndex={-1} className="m3-evi-detail min-w-0" aria-label="证据阅读区">
            <EvidenceRelationshipPanel
              taskId={taskId}
              evidence={selectedEvidence}
              relationship={selectedRelationship}
              missingTargetId={targetEvidenceId ?? undefined}
              relationshipLoadFailed={!routeState.reportVersion && relationshipQuery.hasError}
              reportVersion={routeState.reportVersion}
              reportSection={routeState.section}
            />
            </div>
        </div>
        </>
      )}
    </QueryState>
    </>}
    </>
  )
}
