import type {
  ArtifactType,
  EvidenceItem,
  EvidenceStrength,
  SourceType,
} from '@/types'

import type { EvidenceRelationshipIndex } from './evidenceRelationships'

export type EvidenceSourceFilter = SourceType | 'all'
export type EvidenceStrengthFilter = EvidenceStrength | 'all'
export type EvidenceArtifactFilter = ArtifactType | 'all'

export interface EvidenceFilters {
  search: string
  sourceType: EvidenceSourceFilter
  strength: EvidenceStrengthFilter
  claimId: string | 'all'
  artifactType: EvidenceArtifactFilter
}

export const DEFAULT_EVIDENCE_FILTERS: EvidenceFilters = {
  search: '',
  sourceType: 'all',
  strength: 'all',
  claimId: 'all',
  artifactType: 'all',
}

function matchesSearch(
  item: EvidenceItem,
  search: string,
  relationships: EvidenceRelationshipIndex,
): boolean {
  const normalized = search.trim().toLocaleLowerCase()
  if (!normalized) return true
  const relation = relationships[item.id]
  return [
    item.id,
    item.source_uri,
    item.locator ?? '',
    item.quote_or_summary,
    ...item.used_by,
    ...(relation?.claims.flatMap((claim) => [claim.claimId, claim.claim]) ?? []),
  ].some((value) => value.toLocaleLowerCase().includes(normalized))
}

export function filterEvidence(
  items: EvidenceItem[],
  filters: EvidenceFilters,
  relationships: EvidenceRelationshipIndex,
  targetEvidenceId?: string | null,
): EvidenceItem[] {
  const filtered = items.filter((item) => {
    const relation = relationships[item.id]
    if (filters.sourceType !== 'all' && item.source_type !== filters.sourceType) return false
    if (filters.strength !== 'all' && item.strength !== filters.strength) return false
    if (
      filters.claimId !== 'all' &&
      !relation?.claims.some((claim) => claim.claimId === filters.claimId)
    ) return false
    if (
      filters.artifactType !== 'all' &&
      !relation?.artifacts.some((artifact) => artifact.artifactType === filters.artifactType)
    ) return false
    return matchesSearch(item, filters.search, relationships)
  })

  if (!targetEvidenceId || filtered.some((item) => item.id === targetEvidenceId)) {
    return filtered
  }
  const target = items.find((item) => item.id === targetEvidenceId)
  return target ? [target, ...filtered] : filtered
}

export type { EvidenceRelationshipIndex } from './evidenceRelationships'
