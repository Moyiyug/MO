import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import { useEvidence } from '@/api/evidence'
import { QueryState } from '@/components/common/QueryState'
import { MetricChip } from '@/components/common/visual'
import type { ArtifactType, EvidenceItem } from '@/types'

import { EvidenceFilterBar } from './components/EvidenceFilterBar'
import { EvidenceList } from './components/EvidenceList'
import { EvidenceRelationshipPanel } from './components/EvidenceRelationshipPanel'
import {
  DEFAULT_EVIDENCE_FILTERS,
  filterEvidence,
  type EvidenceFilters,
} from './evidenceFilters'
import { useEvidenceRelationships } from './useEvidenceRelationships'

const EMPTY_EVIDENCE_ITEMS: EvidenceItem[] = []

export function EvidenceView({ taskId }: { taskId: string }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const [filters, setFilters] = useState<EvidenceFilters>(() => ({
    ...DEFAULT_EVIDENCE_FILTERS,
    claimId: searchParams.get('claim') ?? 'all',
  }))
  const evidenceQuery = useEvidence(taskId)
  const relationshipQuery = useEvidenceRelationships(taskId)
  const targetEvidenceId = searchParams.get('evidence')
  const evidenceItems = evidenceQuery.data ?? EMPTY_EVIDENCE_ITEMS
  const filteredItems = useMemo(
    () => filterEvidence(
      evidenceItems,
      filters,
      relationshipQuery.relationships,
      targetEvidenceId,
    ),
    [evidenceItems, filters, relationshipQuery.relationships, targetEvidenceId],
  )
  const selectedEvidenceId = targetEvidenceId && evidenceItems.some((item) => item.id === targetEvidenceId)
    ? targetEvidenceId
    : filteredItems[0]?.id
  const selectedEvidence = evidenceItems.find((item) => item.id === selectedEvidenceId)
  const selectedRelationship = selectedEvidenceId
    ? relationshipQuery.relationships[selectedEvidenceId]
    : undefined

  const claimOptions = useMemo(() => {
    const byId = new Map<string, string>()
    for (const relationship of Object.values(relationshipQuery.relationships)) {
      for (const claim of relationship.claims) byId.set(claim.claimId, claim.claim)
    }
    return [...byId].map(([id, label]) => ({ id, label }))
  }, [relationshipQuery.relationships])
  const artifactOptions = useMemo(() => {
    const types = new Set<ArtifactType>()
    for (const relationship of Object.values(relationshipQuery.relationships)) {
      for (const artifact of relationship.artifacts) types.add(artifact.artifactType)
    }
    return [...types]
  }, [relationshipQuery.relationships])
  const weakCount = evidenceItems.filter((item) => item.strength === 'weak').length
  const missingCount = evidenceItems.filter((item) => item.strength === 'missing').length

  return (
    <QueryState
      isLoading={evidenceQuery.isLoading}
      isError={evidenceQuery.isError}
      error={evidenceQuery.error}
      onRetry={() => void evidenceQuery.refetch()}
      isEmpty={evidenceItems.length === 0}
      emptyTitle="尚无证据"
      emptyDescription="工作流产生的仓库、论文、Web、运行日志与用户确认证据会在此统一索引。"
    >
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

          <EvidenceFilterBar filters={filters} claimOptions={claimOptions} artifactOptions={artifactOptions} onChange={setFilters} />

          {targetEvidenceId && !selectedEvidence && (
            <div className="mt-4 border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">
              链接指向的证据 <code className="break-all">{targetEvidenceId}</code> 当前不存在，其他证据仍可浏览。
            </div>
          )}

          <div className="mt-6 grid min-w-0 gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
            <section className="min-w-0" aria-labelledby="evidence-results-title">
              <div className="mb-3 flex items-center justify-between gap-3">
                <h2 id="evidence-results-title" className="text-base font-semibold">证据索引</h2>
                {relationshipQuery.isLoading && <span className="text-xs text-[var(--mo-ink-muted)]">正在对齐产物关系…</span>}
              </div>
              <EvidenceList
                items={filteredItems}
                selectedEvidenceId={selectedEvidenceId}
                targetEvidenceId={targetEvidenceId}
                onSelect={(evidenceId) => setSearchParams({ evidence: evidenceId })}
              />
            </section>

            <EvidenceRelationshipPanel
              taskId={taskId}
              evidence={selectedEvidence}
              relationship={selectedRelationship}
              missingTargetId={targetEvidenceId ?? undefined}
              relationshipLoadFailed={relationshipQuery.hasError}
            />
          </div>
        </div>
      )}
    </QueryState>
  )
}
