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

export type ReportProgressStatus = 'not_started' | 'running' | 'needs_review' | 'completed'

export type ReportProgressWaitState =
  | 'idle'
  | 'active'
  | 'waiting_model'
  | 'long_running'
  | 'needs_review'
  | 'complete'

export interface ReportGenerationProgress {
  task_id: string
  status: ReportProgressStatus
  phase: string
  phase_label: string
  message: string
  progress_percent: number
  phase_index: number
  phase_count: number
  phase_completed_items: number | null
  phase_total_items: number | null
  current_section_key: CanonicalReportSectionKey | null
  current_section_label: string | null
  started_at: string | null
  updated_at: string | null
  observed_at: string
  elapsed_seconds: number
  stage_elapsed_seconds: number
  estimated_remaining_seconds_low: number | null
  estimated_remaining_seconds_high: number | null
  wait_state: ReportProgressWaitState
  can_leave_page: boolean
  blocker_reason?: string | null
  next_action?: string | null
  required_input?: string | null
  ingest_note?: string | null
  literature_note?: string | null
  comparison_note?: string | null
  recovery?: {
    interrupt_id: string
    expected_plan_version: number
    expected_manifest_fingerprint: string
    failure_code?: string | null
    allowed_actions?: ReportRecoveryAction[]
    requires_unknown_charge_ack?: boolean
    available_actions?: ActionDescriptor[]
  } | null
}

export type ReportRecoveryAction =
  | 'approve_retry'
  | 'choose_bounded_report'
  | 'request_replan'
  | 'reject'

export interface SuggestedBudget {
  max_logical_calls: number
  max_transport_attempts: number
  max_wall_seconds: number
}

export interface ActionDescriptor {
  action: ReportRecoveryAction
  decision_token: string
  requires: Array<'budget' | 'charge_ack'>
  suggested_budget?: SuggestedBudget | null
  charge_ack_message?: string | null
}

export type ComparisonColumnKey =
  | 'core_idea'
  | 'metric_accuracy'
  | 'metric_speed'
  | 'metric_memory'
  | 'data_requirements'
  | 'code_availability'
  | 'maintenance_activity'
  | 'reproducibility'

export type ComparisonCellStatus = 'filled' | 'not_reported' | 'gap'

export type ComparisonCellSource = 'model' | 'server'

export type ComparisonMeasuredBy = 'original_authors' | 'third_party' | 'mo_static_analysis' | 'unknown'

export interface MeasurementConditions {
  metric: string | null
  unit: string | null
  dataset: string | null
  hardware: string | null
  measured_by: ComparisonMeasuredBy
  setting: string | null
}

export interface ComparisonCell {
  column: ComparisonColumnKey
  value: string
  status: ComparisonCellStatus
  source: ComparisonCellSource
  evidence_ids: string[]
  conditions: MeasurementConditions | null
  note: string | null
}

export interface ComparisonRow {
  method_id: string
  name: string
  repo_url: string | null
  cells: ComparisonCell[]
}

export interface ComparabilityNote {
  column: ComparisonColumnKey
  groups: string[][]
  comparable: boolean
  reason: string
}

export interface MethodComparisonScenario {
  scenario: string
  method_ids: string[]
  basis_columns: ComparisonColumnKey[]
  rationale: string
  evidence_ids: string[]
  caveat: string | null
}

export interface ConflictExplanation {
  topic: string
  method_ids: string[]
  left_evidence_ids: string[]
  right_evidence_ids: string[]
  condition_difference: string
}

export interface MethodComparisonTable {
  schema_version: 'method-comparison-v1'
  columns: ComparisonColumnKey[]
  rows: ComparisonRow[]
  comparability: ComparabilityNote[]
  scenarios: MethodComparisonScenario[]
  conflicts: ConflictExplanation[]
}

export interface ReportSectionV3 {
  key: CanonicalReportSectionKey
  title: string
  markdown: string
  primary_artifact_type: ArtifactType
  claims: ResearchReportClaim[]
  evidence_ids: string[]
  warnings: string[]
  comparison_table?: MethodComparisonTable | null
  /** 章节内引用编号（E01…）→ 证据 id；旧快照没有该字段。 */
  cited_evidence?: { ref: string; evidence_id: string }[]
}

export type PublicationLevel = 'reader_ready' | 'reader_ready_with_gaps' | 'blocked' | 'legacy'

export interface GapItem {
  claim_key: string
  section_key: string
  sentence_id: string
  verdict: 'contradicted' | 'insufficient'
}

export interface GapSummary {
  ledger_version: string
  claims: number
  supported: number
  contradicted: number
  insufficient: number
  critical_not_supported: number
  unverified_links: number
  ledger_level?: PublicationLevel | null
  gaps?: GapItem[]
}

export interface ReportSnapshotProvenance {
  renderer_name: string
  renderer_version: string
  source_fingerprint: string
  generation_reason: string
  model_profile_id: string | null
  slot_trace?: { llm_sentences?: number; template_sentences?: number } | null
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
  reader_contract_version?: string | null
  reader_ready?: boolean
  output_language?: 'zh' | 'en' | null
  publication_level?: PublicationLevel | null
  gap_summary?: GapSummary | null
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
