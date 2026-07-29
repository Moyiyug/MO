import type {
  ArtifactType,
  CanonicalReportSectionKey,
  EvidenceItem,
  EvidenceStrength,
  SourceType,
} from '@/types'
import { CANONICAL_REPORT_SECTION_KEYS } from '@/types'

import type { ReportEvidenceRelationship } from '@/types'

import type { EvidenceRelationshipIndex } from './evidenceRelationships'

export type EvidenceSourceFilter = SourceType | 'all'
export type EvidenceStrengthFilter = EvidenceStrength | 'all'
export type EvidenceArtifactFilter = ArtifactType | 'all'
export type EvidenceRelationshipFilter = ReportEvidenceRelationship | 'all'

export interface EvidenceFilters {
  search: string
  sourceType: EvidenceSourceFilter
  strength: EvidenceStrengthFilter
  claimId: string | 'all'
  artifactType: EvidenceArtifactFilter
  relationship: EvidenceRelationshipFilter
}

export const DEFAULT_EVIDENCE_FILTERS: EvidenceFilters = {
  search: '',
  sourceType: 'all',
  strength: 'all',
  claimId: 'all',
  artifactType: 'all',
  relationship: 'all',
}

export interface EvidenceRouteState {
  reportVersion?: number
  section?: CanonicalReportSectionKey
  evidenceId?: string
  claimId: string | 'all'
  relationship: EvidenceRelationshipFilter
}

const RELATIONSHIPS: readonly ReportEvidenceRelationship[] = ['support', 'contradiction', 'gap']

export function parseEvidenceRouteState(searchParams: URLSearchParams): EvidenceRouteState {
  const reportVersionValue = searchParams.get('reportVersion')
  const reportVersion = reportVersionValue && /^\d+$/.test(reportVersionValue)
    ? Number(reportVersionValue)
    : undefined
  const sectionValue = searchParams.get('section')
  const relationshipValue = searchParams.get('relationship')
  const evidenceId = searchParams.get('evidence') || undefined
  const claimId = searchParams.get('claim') || 'all'
  return {
    reportVersion: reportVersion && reportVersion > 0 ? reportVersion : undefined,
    section: sectionValue && CANONICAL_REPORT_SECTION_KEYS.includes(sectionValue as CanonicalReportSectionKey)
      ? sectionValue as CanonicalReportSectionKey
      : undefined,
    evidenceId,
    claimId,
    relationship: relationshipValue && RELATIONSHIPS.includes(relationshipValue as ReportEvidenceRelationship)
      ? relationshipValue as ReportEvidenceRelationship
      : 'all',
  }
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
  reportRelationships: Readonly<Record<string, ReportEvidenceRelationship>> = {},
  reportClaimIds?: Readonly<Record<string, readonly string[]>>,
): EvidenceItem[] {
  const filtered = items.filter((item) => {
    const relation = relationships[item.id]
    if (filters.sourceType !== 'all' && item.source_type !== filters.sourceType) return false
    if (filters.strength !== 'all' && item.strength !== filters.strength) return false
    if (filters.claimId !== 'all') {
      const hasClaim = reportClaimIds
        ? reportClaimIds[item.id]?.includes(filters.claimId)
        : relation?.claims.some((claim) => claim.claimId === filters.claimId)
      if (!hasClaim) return false
    }
    if (filters.relationship !== 'all' && reportRelationships[item.id] !== filters.relationship) return false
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
