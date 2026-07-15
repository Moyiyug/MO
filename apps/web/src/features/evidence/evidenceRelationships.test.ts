import { describe, expect, it } from 'vitest'

import type { ResearchArtifact } from '@/types'

import { buildEvidenceRelationships } from './evidenceRelationships'

const common = {
  task_id: 'task-1',
  version: 1,
  schema_version: '1.0',
  provenance: {
    builder_name: 'fixture', builder_version: '1', authoring_source: 'deterministic_builder' as const,
    plan_version: 1, input_artifact_versions: {}, input_evidence_ids: [], source_fingerprint: 'safe',
    model_profile_id: null, generation_reason: 'workflow', warnings: [],
  },
  created_at: '2026-07-14T00:00:00Z',
  supersedes_id: null,
}

const brief = {
  ...common,
  id: 'brief-1',
  artifact_type: 'research_brief',
  payload: {
    research_question: 'Question', objectives: [], scope: [], assumptions: [], constraints: [],
    inclusion_criteria: [], exclusion_criteria: [], success_criteria: [], unknowns: [],
  },
  claims: [{
    id: 'claim-alpha', claim: 'Alpha is documented', label: 'fact', confidence: 0.8,
    evidence_ids: ['ev-1'], requires_user_review: false,
  }],
  evidence_ids: ['ev-1'],
} as ResearchArtifact

const evidenceMap = {
  ...common,
  id: 'map-1',
  artifact_type: 'evidence_map',
  payload: {
    claim_evidence_links: [
      { claim_id: 'claim-alpha', evidence_ids: ['ev-1'] },
      { claim_id: 'claim-deleted', evidence_ids: ['ev-2'] },
    ],
    contradictions: [], coverage_gaps: [],
    source_strength_summary: { strong: 1, medium: 0, weak: 0, notes: [] },
    unresolved_questions: [],
  },
  claims: [],
  evidence_ids: ['ev-1', 'ev-2'],
} as ResearchArtifact

describe('buildEvidenceRelationships', () => {
  it('indexes artifact claims in both directions and preserves dangling EvidenceMap claim IDs', () => {
    const index = buildEvidenceRelationships([brief, evidenceMap])

    expect(index['ev-1'].claims).toEqual([
      expect.objectContaining({ claimId: 'claim-alpha', artifactType: 'research_brief' }),
    ])
    expect(index['ev-1'].artifacts.map((item) => item.artifactType)).toEqual([
      'research_brief',
      'evidence_map',
    ])
    expect(index['ev-2'].missingClaimIds).toEqual(['claim-deleted'])
  })
})
