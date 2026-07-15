import { describe, expect, it } from 'vitest'

import { ARTIFACT_TYPES } from '@/types'

import { ARTIFACT_PRESENTATIONS } from './artifactPresentation'

describe('artifact presentation registry', () => {
  it('maps all six artifact types to an ordered label and structured renderer', () => {
    expect(Object.keys(ARTIFACT_PRESENTATIONS)).toEqual(ARTIFACT_TYPES)
    expect(ARTIFACT_TYPES.map((type) => ARTIFACT_PRESENTATIONS[type].label)).toEqual([
      '研究简报',
      '研究全景',
      '证据图谱',
      '方法评估',
      '实验计划',
      '决策备忘',
    ])
    for (const type of ARTIFACT_TYPES) {
      expect(ARTIFACT_PRESENTATIONS[type].renderer).toBe(type)
      expect(ARTIFACT_PRESENTATIONS[type].sections.length).toBeGreaterThan(0)
    }
  })

  it('keeps uncertainty, limitations, and falsification fields in the presentation contract', () => {
    expect(ARTIFACT_PRESENTATIONS.research_brief.sections).toContain('unknowns')
    expect(ARTIFACT_PRESENTATIONS.research_landscape.sections).toContain('field_gaps')
    expect(ARTIFACT_PRESENTATIONS.evidence_map.sections).toEqual(
      expect.arrayContaining(['contradictions', 'coverage_gaps', 'unresolved_questions']),
    )
    expect(ARTIFACT_PRESENTATIONS.method_assessment.sections).toContain('limitations')
    expect(ARTIFACT_PRESENTATIONS.experiment_plan.sections).toContain('falsification_criteria')
    expect(ARTIFACT_PRESENTATIONS.experiment_plan.sections).toContain('execution_risks')
    expect(ARTIFACT_PRESENTATIONS.decision_memo.sections).toContain('limitations')
    expect(ARTIFACT_PRESENTATIONS.decision_memo.sections).toContain('required_next_checks')
  })
})
