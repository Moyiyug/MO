import { describe, expect, it } from 'vitest'

import {
  CANONICAL_REPORT_SECTION_KEYS,
  QUALITY_DIMENSIONS,
  type ReportQualityEvaluation,
} from './reportV3'

const blockedEvaluation: ReportQualityEvaluation = {
  id: 'quality-1',
  snapshot_id: 'snapshot-1',
  task_id: 'task-1',
  evaluator_version: 'deterministic-v1',
  deterministic_gate_passed: false,
  dimensions: QUALITY_DIMENSIONS.map((dimension) => ({
    dimension,
    score: 50,
    reasons: ['Fixture reason'],
    issue_codes: dimension === 'claim_evidence_support' ? ['CLAIM_EVIDENCE_MISSING'] : [],
  })),
  aggregate_score: 72,
  blocking_issues: [
    {
      code: 'CLAIM_EVIDENCE_MISSING',
      message: 'A non-pending claim has no evidence.',
      blocking: true,
      artifact_type: 'decision_memo',
      claim_id: 'claim-1',
      evidence_id: null,
    },
  ],
  non_blocking_issues: [],
  evaluator_warnings: [],
  created_at: '2026-07-14T00:00:00Z',
}

describe('Report V3 contracts', () => {
  it('keeps all canonical report section keys in renderer order', () => {
    expect(CANONICAL_REPORT_SECTION_KEYS).toEqual([
      'conclusion',
      'problem_framing',
      'research_landscape',
      'method_comparison',
      'gaps_and_contradictions',
      'experiment_plan',
      'decision_path',
      'limitations_and_references',
    ])
  })

  it('keeps every deterministic quality dimension in canonical order', () => {
    expect(QUALITY_DIMENSIONS).toEqual([
      'research_question_coverage',
      'claim_evidence_support',
      'cross_source_synthesis',
      'uncertainty_contradiction_handling',
      'experiment_actionability',
      'source_quality_provenance',
    ])
  })

  it('preserves blocking issue targets independently from aggregate score', () => {
    expect(blockedEvaluation.aggregate_score).toBe(72)
    expect(blockedEvaluation.deterministic_gate_passed).toBe(false)
    expect(blockedEvaluation.blocking_issues[0]).toMatchObject({
      artifact_type: 'decision_memo',
      claim_id: 'claim-1',
      blocking: true,
    })
  })
})
