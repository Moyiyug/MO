import type {
  ArtifactReference,
  ArtifactType,
  AuthoringSource,
  RegenerateArtifactRequest,
  ResearchReportClaim,
  ResearchArtifact,
} from './researchArtifact'

export const CANONICAL_REPORT_SECTION_KEYS = [
  'conclusion',
  'problem_framing',
  'research_landscape',
  'method_comparison',
  'gaps_and_contradictions',
  'experiment_plan',
  'decision_path',
  'limitations_and_references',
] as const

export type CanonicalReportSectionKey = (typeof CANONICAL_REPORT_SECTION_KEYS)[number]

export type ReportSnapshotStatus = 'draft' | 'blocked' | 'confirmed'

export type ReportConclusionStatus = 'supported' | 'conditional' | 'insufficient'

export interface ReportSectionV3 {
  key: CanonicalReportSectionKey
  title: string
  markdown: string
  primary_artifact_type: ArtifactType
  claims: ResearchReportClaim[]
  evidence_ids: string[]
  warnings: string[]
}

export interface ReportSnapshotProvenance {
  renderer_name: string
  renderer_version: string
  source_fingerprint: string
  generation_reason: string
  model_profile_id: string | null
}

export interface ReportSnapshot {
  id: string
  task_id: string
  version: number
  schema_version: string
  report_template: string
  artifact_references: ArtifactReference[]
  sections: ReportSectionV3[]
  markdown: string
  pending_warnings: string[]
  dependency_warnings: string[]
  status: ReportSnapshotStatus
  quality_evaluation_id: string | null
  provenance: ReportSnapshotProvenance
  created_at: string
  confirmed_at: string | null
  supersedes_id: string | null
  /** Reader metadata is absent on snapshots created before the reader pipeline. */
  conclusion_status?: ReportConclusionStatus | null
  reading_time_minutes?: number | null
  narrative_workflow_version?: string | null
  reader_ready?: boolean
  output_language?: 'zh' | 'en' | null
}

export const QUALITY_DIMENSIONS = [
  'research_question_coverage',
  'claim_evidence_support',
  'cross_source_synthesis',
  'uncertainty_contradiction_handling',
  'experiment_actionability',
  'source_quality_provenance',
] as const

export type QualityDimension = (typeof QUALITY_DIMENSIONS)[number]

export interface QualityDimensionResult {
  dimension: QualityDimension
  score: number
  reasons: string[]
  issue_codes: string[]
}

export interface QualityIssue {
  code: string
  message: string
  blocking: boolean
  artifact_type: ArtifactType | null
  claim_id: string | null
  evidence_id: string | null
}

export interface ReportQualityEvaluation {
  id: string
  snapshot_id: string
  task_id: string
  evaluator_version: string
  deterministic_gate_passed: boolean
  dimensions: QualityDimensionResult[]
  aggregate_score: number
  blocking_issues: QualityIssue[]
  non_blocking_issues: QualityIssue[]
  evaluator_warnings: string[]
  created_at: string
}

export interface ReportFeedback {
  id: string
  task_id: string
  target_kind: 'artifact' | 'section' | 'report'
  target_key: string
  base_version: number
  feedback: string
  idempotency_key: string
  authoring_source: AuthoringSource
  created_at: string
  applied_artifact_version: number | null
  applied_snapshot_version: number | null
}

export interface ReportSnapshotSummary {
  id: string
  task_id: string
  version: number
  status: ReportSnapshotStatus
  aggregate_score: number | null
  created_at: string
}

export interface ReportQualitySummary {
  id: string
  snapshot_id: string
  evaluator_version: string
  aggregate_score: number
  is_blocked: boolean
  blocking_issue_codes: string[]
}

export interface RegenerationResult {
  artifact: ResearchArtifact
  snapshot: ReportSnapshotSummary
  evaluation: ReportQualitySummary
  feedback_id: string
}

export interface DiffValue {
  before: unknown | null
  after: unknown | null
  children: Record<string, DiffValue>
}

export interface ReportVersionDiffResponse {
  task_id: string
  from_version: number
  to_version: number
  diff: DiffValue
}

export type RegenerateSectionRequest = RegenerateArtifactRequest

export interface ConfirmReportRequest {
  snapshot_version: number | null
}
