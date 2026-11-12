import type { ExperimentDesign, ExperimentReview } from './experimentDesign'
import type { ReportClaim } from './report'

export const ARTIFACT_TYPES = [
  'research_brief',
  'research_landscape',
  'evidence_map',
  'method_assessment',
  'experiment_plan',
  'decision_memo',
] as const

export type ArtifactType = (typeof ARTIFACT_TYPES)[number]

export const AUTHORING_SOURCES = [
  'deterministic_builder',
  'model_enhanced',
  'targeted_regeneration',
  'user_revision',
] as const

export type AuthoringSource = (typeof AUTHORING_SOURCES)[number]

export type LandscapeEntityType = 'repository' | 'paper' | 'web' | 'approach'

export interface MethodFamily {
  id: string
  name: string
  description: string
}

export interface LandscapeEntity {
  id: string
  entity_type: LandscapeEntityType
  name: string
  summary: string | null
  evidence_ids: string[]
}

export interface LandscapeRelationship {
  source_id: string
  target_id: string
  relationship: string
  evidence_ids: string[]
}

export interface SourceCoverage {
  repository_count: number
  paper_count: number
  web_count: number
  approach_count: number
  notes: string[]
}

export interface ClaimEvidenceLink {
  claim_id: string
  evidence_ids: string[]
}

export interface EvidenceSide {
  summary: string
  evidence_ids: string[]
}

export interface Contradiction {
  topic: string
  left: EvidenceSide
  right: EvidenceSide
  resolution_status: string
}

export interface CoverageGap {
  topic: string
  reason: string
  required_evidence: string[]
  controls_decision?: boolean | null
  affected_claim_ids?: string[]
  code?: string | null
  object_refs?: string[]
  criterion_id?: string | null
}

export interface SourceStrengthSummary {
  strong: number
  medium: number
  weak: number
  notes: string[]
}

export interface ComparisonEvidence {
  criterion: string
  assessment: string
  evidence_ids: string[]
  claim_id?: string | null
}

export interface MethodAssessment {
  method_id: string
  repo_url?: string | null
  name: string
  conceptual_contribution: string
  empirical_support: string
  implementation_maturity: string
  reproducibility: string
  transferability: string
  limitations: string[]
  comparison_evidence: ComparisonEvidence[]
}

export interface ExperimentHypothesis {
  id: string
  statement: string
  rationale: string
  evidence_ids: string[]
  falsification_criteria: string[]
}

export interface ExperimentVariables {
  independent: string[]
  dependent: string[]
  controlled: string[]
}

export interface Recommendation {
  scenario: string
  recommendation: string
  rationale: string
  evidence_ids: string[]
  requires_user_review: true
}

export interface AlternativeOption {
  name: string
  tradeoffs: string[]
  evidence_ids: string[]
}

export interface DecisionTrigger {
  condition: string
  action: string
}

export interface ResearchBriefPayload {
  research_question: string
  objectives: string[]
  scope: string[]
  assumptions: string[]
  constraints: string[]
  inclusion_criteria: string[]
  exclusion_criteria: string[]
  success_criteria: string[]
  unknowns: string[]
}

export interface ResearchLandscapePayload {
  method_families: MethodFamily[]
  entities: LandscapeEntity[]
  relationships: LandscapeRelationship[]
  field_gaps: string[]
  source_coverage: SourceCoverage
}

export interface EvidenceMapPayload {
  claim_evidence_links: ClaimEvidenceLink[]
  contradictions: Contradiction[]
  coverage_gaps: CoverageGap[]
  source_strength_summary: SourceStrengthSummary
  unresolved_questions: string[]
}

export interface MethodAssessmentPayload {
  methods: MethodAssessment[]
}

export interface ExperimentPlanPayload {
  hypotheses: ExperimentHypothesis[]
  baselines: string[]
  variables: ExperimentVariables
  datasets: string[]
  metrics: string[]
  ablations: string[]
  resource_requirements: string[]
  falsification_criteria: string[]
  expected_outputs: string[]
  execution_risks: string[]
  experiment_design?: ExperimentDesign | null
  experiment_review?: ExperimentReview | null
}

export interface DecisionMemoPayload {
  decision_scope: string
  recommendations: Recommendation[]
  alternatives: AlternativeOption[]
  decision_triggers: DecisionTrigger[]
  limitations: string[]
  required_next_checks: string[]
  confidence_statement: string
}

export interface ArtifactPayloadByType {
  research_brief: ResearchBriefPayload
  research_landscape: ResearchLandscapePayload
  evidence_map: EvidenceMapPayload
  method_assessment: MethodAssessmentPayload
  experiment_plan: ExperimentPlanPayload
  decision_memo: DecisionMemoPayload
}

export type ArtifactPayload = ArtifactPayloadByType[ArtifactType]

export interface ResearchReportClaim extends ReportClaim {
  confidence: number
  requires_user_review: boolean
}

export interface ArtifactProvenance {
  builder_name: string
  builder_version: string
  authoring_source: AuthoringSource
  plan_version: number | null
  input_artifact_versions: Partial<Record<ArtifactType, number>>
  input_evidence_ids: string[]
  source_fingerprint: string
  model_profile_id: string | null
  generation_reason: string
  warnings: string[]
}

export interface ArtifactEnvelope<
  TType extends ArtifactType,
  TPayload extends ArtifactPayloadByType[TType],
> {
  id: string
  task_id: string
  artifact_type: TType
  version: number
  schema_version: string
  payload: TPayload
  claims: ResearchReportClaim[]
  evidence_ids: string[]
  provenance: ArtifactProvenance
  created_at: string
  supersedes_id: string | null
}

export type ResearchArtifact = {
  [TType in ArtifactType]: ArtifactEnvelope<TType, ArtifactPayloadByType[TType]>
}[ArtifactType]

export interface ArtifactReference {
  artifact_type: ArtifactType
  artifact_id: string
  version: number
}

export interface ArtifactProvenanceSummary {
  builder_name: string
  builder_version: string
  authoring_source: AuthoringSource
  source_fingerprint: string
  model_profile_id: string | null
}

export interface EvidenceCoverageSummary {
  referenced_count: number
  resolved_count: number
  missing_count: number
}

export interface ArtifactSummary {
  artifact_type: ArtifactType
  artifact_id: string
  version: number
  created_at: string
  available_versions: number[]
  provenance: ArtifactProvenanceSummary | null
  evidence_coverage: EvidenceCoverageSummary
  blocker_count: number
  current_snapshot_reference: ArtifactReference | null
}

export type ArtifactChangeType = 'added' | 'removed' | 'changed'

export interface ArtifactDifference {
  path: string
  change_type: ArtifactChangeType
  before: unknown | null
  after: unknown | null
}

export interface ArtifactVersionDiffResponse {
  task_id: string
  artifact_type: ArtifactType
  from_version: number
  to_version: number
  differences: ArtifactDifference[]
}

export interface RegenerateArtifactRequest {
  base_version: number
  feedback: string
  feedback_category?: 'depth' | 'accuracy' | 'structure' | 'examples' | 'repetition' | 'evidence_boundary'
  idempotency_key: string
  approved_regeneration_plan_id?: string | null
  expected_plan_fingerprint?: string | null
}
