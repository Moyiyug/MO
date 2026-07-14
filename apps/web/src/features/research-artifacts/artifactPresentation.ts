import type { ArtifactType } from '@/types'

interface ArtifactPresentation {
  code: string
  label: string
  description: string
  renderer: ArtifactType
  sections: readonly string[]
}

export const ARTIFACT_PRESENTATIONS: Record<ArtifactType, ArtifactPresentation> = {
  research_brief: {
    code: 'A-01',
    label: '研究简报',
    description: '界定问题、范围、约束与成功标准。',
    renderer: 'research_brief',
    sections: [
      'research_question',
      'objectives',
      'scope',
      'assumptions',
      'constraints',
      'inclusion_criteria',
      'exclusion_criteria',
      'success_criteria',
      'unknowns',
    ],
  },
  research_landscape: {
    code: 'A-02',
    label: '研究全景',
    description: '组织方法家族、实体、关系与来源覆盖。',
    renderer: 'research_landscape',
    sections: ['method_families', 'entities', 'relationships', 'field_gaps', 'source_coverage'],
  },
  evidence_map: {
    code: 'A-03',
    label: '证据图谱',
    description: '展示论断连接、矛盾、覆盖缺口与未解问题。',
    renderer: 'evidence_map',
    sections: [
      'claim_evidence_links',
      'contradictions',
      'coverage_gaps',
      'source_strength_summary',
      'unresolved_questions',
    ],
  },
  method_assessment: {
    code: 'A-04',
    label: '方法评估',
    description: '对比概念贡献、经验支持、成熟度与可复现性。',
    renderer: 'method_assessment',
    sections: [
      'conceptual_contribution',
      'empirical_support',
      'implementation_maturity',
      'reproducibility',
      'transferability',
      'limitations',
      'comparison_evidence',
    ],
  },
  experiment_plan: {
    code: 'A-05',
    label: '实验计划',
    description: '记录假设、变量、基线、消融、资源与证伪条件。',
    renderer: 'experiment_plan',
    sections: [
      'hypotheses',
      'baselines',
      'variables',
      'datasets',
      'metrics',
      'ablations',
      'resource_requirements',
      'falsification_criteria',
      'expected_outputs',
      'execution_risks',
    ],
  },
  decision_memo: {
    code: 'A-06',
    label: '决策备忘',
    description: '汇总场景化建议、备选项、触发条件与后续检查。',
    renderer: 'decision_memo',
    sections: [
      'decision_scope',
      'recommendations',
      'alternatives',
      'decision_triggers',
      'limitations',
      'required_next_checks',
      'confidence_statement',
    ],
  },
}
