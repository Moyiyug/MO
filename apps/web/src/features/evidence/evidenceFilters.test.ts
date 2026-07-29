import { describe, expect, it } from 'vitest'

import type { EvidenceItem } from '@/types'

import {
  DEFAULT_EVIDENCE_FILTERS,
  filterEvidence,
  parseEvidenceRouteState,
  type EvidenceRelationshipIndex,
} from './evidenceFilters'

const evidence: EvidenceItem[] = [
  {
    id: 'ev-strong',
    task_id: 'task-1',
    source_type: 'repo_file',
    source_uri: 'repo://alpha/readme',
    locator: 'README.md:10',
    quote_or_summary: 'Alpha implementation details',
    strength: 'strong',
    material_type: null,
    used_by: ['repo_ingest'],
    created_at: '2026-07-14T00:00:00Z',
  },
  {
    id: 'ev-weak',
    task_id: 'task-1',
    source_type: 'paper',
    source_uri: 'paper://beta',
    locator: null,
    quote_or_summary: 'Beta benchmark is small',
    strength: 'weak',
    material_type: null,
    used_by: [],
    created_at: '2026-07-14T00:01:00Z',
  },
  {
    id: 'ev-missing',
    task_id: 'task-1',
    source_type: 'web',
    source_uri: 'https://example.test/gamma',
    locator: null,
    quote_or_summary: 'Gamma claim has no primary source',
    strength: 'missing',
    material_type: null,
    used_by: [],
    created_at: '2026-07-14T00:02:00Z',
  },
]

const relationships: EvidenceRelationshipIndex = {
  'ev-strong': {
    evidenceId: 'ev-strong',
    artifacts: [{ artifactType: 'research_brief', artifactId: 'brief-1', version: 1 }],
    claims: [{
      claimId: 'claim-alpha',
      claim: 'Alpha is documented',
      label: 'fact',
      artifactType: 'research_brief',
      artifactId: 'brief-1',
      artifactVersion: 1,
    }],
    missingClaimIds: [],
  },
}

describe('filterEvidence', () => {
  it('combines source, strength, and text search', () => {
    expect(filterEvidence(evidence, {
      ...DEFAULT_EVIDENCE_FILTERS,
      sourceType: 'repo_file',
      strength: 'strong',
      search: 'alpha',
    }, relationships).map((item) => item.id)).toEqual(['ev-strong'])
  })

  it('keeps weak and missing evidence visible by default', () => {
    expect(filterEvidence(evidence, DEFAULT_EVIDENCE_FILTERS, relationships).map((item) => item.id))
      .toEqual(['ev-strong', 'ev-weak', 'ev-missing'])
  })

  it('combines claim and artifact relationship filters', () => {
    expect(filterEvidence(evidence, {
      ...DEFAULT_EVIDENCE_FILTERS,
      claimId: 'claim-alpha',
      artifactType: 'research_brief',
    }, relationships).map((item) => item.id)).toEqual(['ev-strong'])
  })

  it('keeps a query-string target visible and first even when filters exclude it', () => {
    expect(filterEvidence(evidence, {
      ...DEFAULT_EVIDENCE_FILTERS,
      sourceType: 'repo_file',
      strength: 'strong',
    }, relationships, 'ev-missing').map((item) => item.id)).toEqual([
      'ev-missing',
      'ev-strong',
    ])
  })

  it('round-trips reader report URL state and safely ignores invalid values', () => {
    expect(parseEvidenceRouteState(new URLSearchParams(
      'reportVersion=4&section=method_comparison&evidence=ev-strong&claim=claim-alpha&relationship=contradiction',
    ))).toMatchObject({
      reportVersion: 4,
      section: 'method_comparison',
      evidenceId: 'ev-strong',
      claimId: 'claim-alpha',
      relationship: 'contradiction',
    })
    expect(parseEvidenceRouteState(new URLSearchParams(
      'reportVersion=0&section=not-a-section&evidence=&relationship=unsupported',
    ))).toMatchObject({
      reportVersion: undefined,
      section: undefined,
      evidenceId: undefined,
      relationship: 'all',
    })
  })
})
