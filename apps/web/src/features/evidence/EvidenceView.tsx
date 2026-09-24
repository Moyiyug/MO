import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { useEvidence } from '@/api/evidence'
import { useReportEvidenceIndex } from '@/api/reportV3'
import { QueryState } from '@/components/common/QueryState'
import { MetricChip } from '@/components/common/visual'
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
      className="mt-2 text-xs text-amber-950"
      onToggle={(event) => setIsOpen(event.currentTarget.open)}
    >
      <summary className="cursor-pointer">技术详情</summary>
      {isOpen && <p className="mt-2 break-all font-mono">{evidenceId}</p>}
    </details>
  )
}

export function EvidenceView({ taskId }: { taskId: string }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const routeState = useMemo(() => parseEvidenceRouteState(searchParams), [searchParams])
  const [filters, setFilters] = useState<EvidenceFilters>(() => ({
    ...DEFAULT_EVIDENCE_FILTERS,
    claimId: routeState.claimId,
    relationship: routeState.relationship,
  }))
  const evidenceQuery = useEvidence(taskId)
  const reportEvidenceQuery = useReportEvidenceIndex(taskId, routeState.reportVersion)
  const relationshipQuery = useEvidenceRelationships(taskId)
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
    () => Object.fromEntries((reportEvidenceQuery.data?.items ?? []).map((item) => [item.evidence_id, item])),
    [reportEvidenceQuery.data],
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
    setSearchParams(next)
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

  return (
    <QueryState
      isLoading={routeState.reportVersion ? reportEvidenceQuery.isLoading : evidenceQuery.isLoading}
      isError={routeState.reportVersion ? reportEvidenceQuery.isError : evidenceQuery.isError}
      error={routeState.reportVersion ? reportEvidenceQuery.error : evidenceQuery.error}
      onRetry={() => {
        if (routeState.reportVersion) void reportEvidenceQuery.refetch()
        else void evidenceQuery.refetch()
      }}
      isEmpty={evidenceItems.length === 0 && (reportEvidenceQuery.data?.unresolved_references?.length ?? 0) === 0}
      emptyTitle="尚无证据"
      emptyDescription="工作流产生的仓库、论文、Web、运行日志与用户确认证据会在此统一索引。"
    >
      {(reportEvidenceQuery.data?.unresolved_references?.length ?? 0) > 0 && routeState.reportVersion && (
        <p className="mo-page-shell py-4 text-sm text-amber-900" role="status">
          该版本的证据内容无法核实
        </p>
      )}
      {evidenceItems.length > 0 && (
        <div className="mo-page-shell min-w-0 py-6">
          <header className="border-t-2 border-blue-700 pt-5">
            <p className="font-mono text-xs uppercase text-blue-700">EVIDENCE INDEX / RELATION</p>
            <h1 className="mt-2 text-2xl font-semibold">证据工作台</h1>
            <p className="mt-2 max-w-3xl text-sm text-[var(--mo-ink-muted)]">
              弱证据、缺失证据与断开的关系不会默认隐藏。选中证据可反查论断与版本化研究产物。
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <MetricChip label="全部证据" value={evidenceItems.length} tone="blue" />
              <MetricChip label="弱证据" value={weakCount} tone={weakCount > 0 ? 'amber' : 'green'} />
              <MetricChip label="缺失证据" value={missingCount} tone={missingCount > 0 ? 'red' : 'green'} />
              <MetricChip label="当前结果" value={filteredItems.length} tone="slate" />
            </div>
          </header>

          <EvidenceFilterBar filters={effectiveFilters} claimOptions={claimOptions} artifactOptions={artifactOptions} onChange={handleFiltersChange} />

          {routeState.reportVersion && reportEvidenceQuery.data && reportEvidenceQuery.data.later_versions.length > 0 && (
            <div className="mt-4 border border-blue-300 bg-blue-50 p-3 text-sm text-blue-950">
              正在查看报告 v{routeState.reportVersion} 的历史证据
            </div>
          )}

          {targetEvidenceId && !selectedEvidence && (
            <div className="mt-4 border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
              <p>链接指向的证据当前不存在，其他证据仍可浏览。</p>
              <TechnicalDetails key={targetEvidenceId} evidenceId={targetEvidenceId} />
            </div>
          )}

          <div className="mt-6 grid min-w-0 gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
            <section className="min-w-0" aria-labelledby="evidence-results-title">
              <div className="mb-3 flex items-center justify-between gap-3">
                <h2 id="evidence-results-title" className="text-base font-semibold">证据索引</h2>
                {!routeState.reportVersion && relationshipQuery.isLoading && <span className="text-xs text-[var(--mo-ink-muted)]">正在对齐产物关系…</span>}
              </div>
              <EvidenceList
                items={filteredItems}
                selectedEvidenceId={selectedEvidenceId}
                targetEvidenceId={targetEvidenceId}
                readerItems={readerItems}
                onSelect={(evidenceId) => updateSearchParams({ evidence: evidenceId })}
              />
            </section>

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
      )}
    </QueryState>
  )
}
