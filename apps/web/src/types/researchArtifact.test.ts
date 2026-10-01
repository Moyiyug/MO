import { describe, expect, it } from 'vitest'

import {
  ARTIFACT_TYPES,
  type ArtifactEnvelope,
  type ArtifactPayloadByType,
  type ArtifactType,
  type MethodAssessment,
  type ResearchArtifact,
} from './researchArtifact'

const payloads: ArtifactPayloadByType = {
  research_brief: {
    research_question: 'Which method is suitable?',
    objectives: ['Compare methods'],
    scope: ['Public repositories'],
    assumptions: ['Documentation is current'],
    constraints: ['Offline evaluation'],
    inclusion_criteria: ['Has source code'],
    exclusion_criteria: ['Archived projects'],
    success_criteria: ['Evidence-backed decision'],
    unknowns: ['Training cost'],
  },
  research_landscape: {
    method_families: [{ id: 'family-1', name: 'Retrieval', description: 'Retrieval methods' }],
    entities: [
      {
        id: 'repo-1',
        entity_type: 'repository',
        name: 'Example repository',
        summary: 'Reference implementation',
        evidence_ids: ['ev-1'],
      },
    ],
    relationships: [
      {
        source_id: 'repo-1',
        target_id: 'family-1',
        relationship: 'implements',
        evidence_ids: ['ev-1'],
      },
    ],
    field_gaps: ['No shared benchmark'],
    source_coverage: {
      repository_count: 1,
      paper_count: 0,
      web_count: 0,
      approach_count: 1,
      notes: [],
    },
  },
  evidence_map: {
    claim_evidence_links: [{ claim_id: 'claim-1', evidence_ids: ['ev-1'] }],
    contradictions: [
      {
        topic: 'Performance',
        left: { summary: 'Fast', evidence_ids: ['ev-1'] },
        right: { summary: 'Slow', evidence_ids: ['ev-2'] },
        resolution_status: 'unresolved',
      },
    ],
    coverage_gaps: [
      { topic: 'Cost', reason: 'No measurements', required_evidence: ['run log'] },
    ],
    source_strength_summary: { strong: 1, medium: 0, weak: 1, notes: [] },
    unresolved_questions: ['What is the serving cost?'],
  },
  method_assessment: {
    methods: [
      {
        method_id: 'method-1',
        name: 'Method one',
        conceptual_contribution: 'Contribution',
        empirical_support: 'Limited',
        implementation_maturity: 'Prototype',
        reproducibility: 'Static assessment',
        transferability: 'Unknown',
        repo_url: 'https://github.com/example/method-one',
        limitations: ['Small benchmark'],
        comparison_evidence: [
          {
            criterion: 'Quality',
            assessment: 'Promising',
            evidence_ids: ['ev-1'],
            claim_id: 'comparison-method-one',
          },
        ],
      },
    ],
  },
  experiment_plan: {
    hypotheses: [
      {
        id: 'hypothesis-1',
        statement: 'Method one improves quality',
        rationale: 'Prior evidence',
        evidence_ids: ['ev-1'],
        falsification_criteria: ['No improvement over baseline'],
      },
    ],
    baselines: ['Baseline'],
    variables: { independent: ['method'], dependent: ['quality'], controlled: ['data'] },
    datasets: ['Fixture dataset'],
    metrics: ['Accuracy'],
    ablations: ['Without retrieval'],
    resource_requirements: ['CPU'],
    falsification_criteria: ['No measurable gain'],
    expected_outputs: ['Comparison table'],
    execution_risks: ['Dataset shift'],
  },
  decision_memo: {
    decision_scope: 'Prototype selection',
    recommendations: [
      {
        scenario: 'Offline prototype',
        recommendation: 'Use method one',
        rationale: 'Best supported option',
        evidence_ids: ['ev-1'],
        requires_user_review: true,
      },
    ],
    alternatives: [{ name: 'Method two', tradeoffs: ['Less evidence'], evidence_ids: [] }],
    decision_triggers: [{ condition: 'Cost exceeds budget', action: 'Re-evaluate' }],
    limitations: ['No run log'],
    required_next_checks: ['Run bounded benchmark'],
    confidence_statement: 'Medium confidence',
  },
}

function artifactFixture<TType extends ArtifactType>(
  artifactType: TType,
  index: number,
): ArtifactEnvelope<TType, ArtifactPayloadByType[TType]> {
  return {
    id: `artifact-${index}`,
    task_id: 'task-1',
    artifact_type: artifactType,
    version: 1,
    schema_version: '1.0',
    payload: payloads[artifactType],
    claims: [],
    evidence_ids: [],
    provenance: {
      builder_name: 'fixture_builder',
      builder_version: '1',
      authoring_source: 'deterministic_builder',
      plan_version: 1,
      input_artifact_versions: {},
      input_evidence_ids: [],
      source_fingerprint: `fingerprint-${index}`,
      model_profile_id: null,
      generation_reason: 'workflow',
      warnings: [],
    },
    created_at: '2026-07-14T00:00:00Z',
    supersedes_id: null,
  }
}

describe('ResearchArtifact contracts', () => {
  it('keeps all six canonical artifact types in workflow order', () => {
    expect(ARTIFACT_TYPES).toEqual([
      'research_brief',
      'research_landscape',
      'evidence_map',
      'method_assessment',
      'experiment_plan',
      'decision_memo',
    ])
  })

  it('supports one valid typed payload for every artifact discriminator', () => {
    const artifacts: ResearchArtifact[] = [
      artifactFixture('research_brief', 1),
      artifactFixture('research_landscape', 2),
      artifactFixture('evidence_map', 3),
      artifactFixture('method_assessment', 4),
      artifactFixture('experiment_plan', 5),
      artifactFixture('decision_memo', 6),
    ]

    expect(artifacts.map((artifact) => artifact.artifact_type)).toEqual(ARTIFACT_TYPES)
    const current = artifacts[3]
    expect(current.artifact_type).toBe('method_assessment')
    if (current.artifact_type !== 'method_assessment') {
      throw new Error('expected method assessment')
    }
    expect(current.payload.methods[0].repo_url).toBe('https://github.com/example/method-one')
    expect(current.payload.methods[0].comparison_evidence[0].claim_id).toBe(
      'comparison-method-one',
    )
  })

  it('still accepts a stored method assessment without repo_url or claim_id', () => {
    const legacy: MethodAssessment = {
      method_id: 'method-1',
      name: 'Method one',
      conceptual_contribution: 'Contribution',
      empirical_support: 'Limited',
      implementation_maturity: 'Prototype',
      reproducibility: 'Static assessment',
      transferability: 'Unknown',
      limitations: [],
      comparison_evidence: [
        { criterion: 'Quality', assessment: 'Promising', evidence_ids: ['ev-1'] },
      ],
    }

    expect(legacy.repo_url).toBeUndefined()
    expect(legacy.comparison_evidence[0].claim_id).toBeUndefined()
  })
})
