import { describe, expect, it } from 'vitest'

import {
  CANONICAL_REPORT_SECTION_KEYS,
  QUALITY_DIMENSIONS,
} from './reportV3'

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
})
