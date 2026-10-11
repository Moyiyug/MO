import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { ResearchArtifact } from '@/types'

import { ArtifactProvenance } from './ArtifactProvenance'

process.env.TZ = 'UTC'

const stamp = '2026-06-01T12:00:00Z'

const artifact = {
  id: 'brief-1',
  task_id: 'task-1',
  artifact_type: 'research_brief',
  version: 1,
  schema_version: '1.0',
  payload: {
    research_question: 'Question',
    objectives: [],
    scope: [],
    assumptions: [],
    constraints: [],
    inclusion_criteria: [],
    exclusion_criteria: [],
    success_criteria: [],
    unknowns: [],
  },
  claims: [],
  evidence_ids: [],
  provenance: {
    builder_name: 'fixture',
    builder_version: '1',
    authoring_source: 'deterministic_builder',
    plan_version: 1,
    input_artifact_versions: {},
    input_evidence_ids: [],
    source_fingerprint: 'safe',
    model_profile_id: null,
    generation_reason: 'workflow',
    warnings: [],
  },
  created_at: stamp,
  supersedes_id: null,
} as ResearchArtifact

describe('ArtifactProvenance UTC timestamps', () => {
  it('renders a Z timestamp with the same toLocaleString result', () => {
    const expected = new Date(stamp).toLocaleString('zh-CN', {
      dateStyle: 'medium',
      timeStyle: 'short',
    })
    render(<ArtifactProvenance artifact={artifact} />)
    expect(new Date(stamp).getTime()).toBe(Date.UTC(2026, 5, 1, 12, 0, 0))
    expect(screen.getByText(expected)).toBeInTheDocument()
  })
})
