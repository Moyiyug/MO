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
  /** 证据太少的章节已并入其他章节，读者端不显示（旧快照没有该字段）。 */
  hidden?: boolean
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

export type MechanismPhase = 'build' | 'query' | 'train' | 'predict' | 'forward' | 'load' | 'generate' | 'persist' | 'other'
export type MechanismStepStatus = 'confirmed' | 'unconfirmed' | 'template'
export type MechanismLanguage = 'python' | 'cpp' | 'c' | 'other'
export type MechanismBindingKind = 'pybind11' | 'swig' | 'ctypes' | 'cpython' | 'cython' | 'pure_python' | 'unknown'
export type MechanismUncoveredReason = 'cap_files' | 'cap_functions' | 'side_branch' | 'parse_failed' | 'binding_unresolved'
export type MechanismEdgeKind = 'call' | 'next' | 'loop' | 'branch'
export type MechanismRepoStatus = 'ok' | 'partial' | 'skipped' | 'failed'

export interface CodeLocation {
  path: string
  start_line: number
  end_line: number
  symbol: string | null
  language: MechanismLanguage
}

export interface MechanismStep {
  step_id: string
  order: number
  phase: MechanismPhase
  title: string
  what: string
  inputs: string[]
  outputs: string[]
  why: string
  params: string[]
  locations: CodeLocation[]
  evidence_ids: string[]
  status: MechanismStepStatus
  note: string | null
}

export interface MechanismEdge {
  source: string
  target: string
  kind: MechanismEdgeKind
  label: string | null
}

export interface UncoveredItem {
  what: string
  reason: MechanismUncoveredReason
  hint: CodeLocation | null
}

export interface MechanismPath {
  path_id: string
  phase: MechanismPhase
  title: string
  entry: CodeLocation
  steps: MechanismStep[]
  edges: MechanismEdge[]
  analogy: string | null
  uncovered: UncoveredItem[]
}

export interface ParamCard {
  name: string
  meaning: string
  effect_up: string
  effect_down: string
  typical: string | null
  locations: CodeLocation[]
  status: MechanismStepStatus
}

export interface Highlight {
  title: string
  explanation: string
  step_ids: string[]
  evidence_ids: string[]
}

export interface Misconception {
  wrong: string
  right: string
  step_ids: string[]
}

export interface TokenUsage {
  prompt: number
  completion: number
}

export interface Coverage {
  files_read: number
  functions_traced: number
  llm_calls: number
  cost_tokens: TokenUsage
  capped: boolean
}

export interface RepoMechanism {
  source_uri: string
  repo_name: string
  snapshot_ref: string | null
  languages: string[]
  binding_kind: MechanismBindingKind
  one_line: string | null
  signature_map: string
  paths: MechanismPath[]
  params: ParamCard[]
  highlights: Highlight[]
  misconceptions: Misconception[]
  coverage: Coverage
  status: MechanismRepoStatus
  skip_reason: string | null
  size_note?: string | null
}

export interface PhaseAlignment {
  phase: MechanismPhase
  step_pairs: Array<[string | null, string | null]>
  note: string | null
}

export interface MechanismExplainer {
  schema_version: 'mechanism-v1'
  repos: RepoMechanism[]
  alignments: PhaseAlignment[]
  generated_at: string | null
}

export interface FigureCell {
  step_id: string
  repo_index: number
  order: number
  lines: string[]
  status: MechanismStepStatus
  x: number
  y: number
  w: number
  h: number
}

export interface FigureRow {
  index: number
  y: number
  h: number
  cells: Array<FigureCell | null>
  diff: boolean
}

export interface FigureEdge {
  kind: 'next' | 'loop'
  repo_index: number
  source: string
  target: string
  d: string
  label: string | null
}

export interface FigureLayout {
  figure_id: string
  number: string
  caption: string
  columns: string[]
  width: number
  height: number
  rows: FigureRow[]
  edges: FigureEdge[]
  desc: string
}

export interface MechanismFigure {
  phase: MechanismPhase
  layout: FigureLayout
  svg: string
}

export type PaperRole = 'original' | 'survey' | 'benchmark' | 'application' | 'related'

export type SeedOrigin = 'repo_citation' | 'citation_graph' | 'keyword_search' | 'user_paper'

export type FulltextKind = 'arxiv_html' | 'pdf' | 'abstract_only'

export type CardStatus = 'extracted' | 'partial' | 'template'

export type SourceStatus = 'ok' | 'unavailable' | 'rate_limited' | 'skipped'

export type ScoutStatus = 'ok' | 'partial' | 'skipped' | 'failed'

export interface PaperPick {
  paper_key: string
  role: PaperRole
  repo_url: string
  score: number
  reason: string
  origin: SeedOrigin
  signals?: Record<string, unknown>
}

export interface CardField {
  text: string
  quote: string
  section: string
  verified: boolean
}

export interface KeyNumber {
  metric: string
  value: string
  setting: string
  quote: string
  verified: boolean
  model?: string
  dataset?: string
}

export interface PaperCard {
  paper_key: string
  card_version: string
  title: string
  year: number | null
  venue: string | null
  url: string
  fulltext_kind: FulltextKind
  problem: CardField | null
  method: CardField | null
  rationale: CardField | null
  setup: CardField | null
  key_numbers: KeyNumber[]
  limitations: CardField | null
  status: CardStatus
  cost_tokens: number
}

export interface StepPaperLink {
  repo_url: string
  step_id: string
  paper_key: string
  matched_terms: string[]
  quote: string
}

/** 淘汰预览。后端是松散字典，读者侧用到标题和中文原因。 */
export interface RejectedPaperPreview {
  title?: string
  reason_code?: string
  reason_zh?: string
}

export interface PaperScoutResult {
  schema_version: string
  picks: PaperPick[]
  cards: PaperCard[]
  step_links: StepPaperLink[]
  rejected_preview: RejectedPaperPreview[]
  source_status: Record<string, SourceStatus>
  status: ScoutStatus
  skip_reason: string | null
  calls_used: number
  evidence_index: Record<string, string>
}

export interface ReportSnapshotProvenance {
  renderer_name: string
  renderer_version: string
  source_fingerprint: string
  generation_reason: string
  model_profile_id: string | null
  slot_trace?: { llm_sentences?: number; template_sentences?: number } | null
  /** 快照表没有论文列时，结果留在这里。 */
  usage_summary?: { papers?: PaperScoutResult | null } | null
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
  /** 机制解读。旧快照没有该字段。 */
  mechanism?: MechanismExplainer | null
  /** 论文插图布局与静态 SVG。旧快照没有该字段。 */
  mechanism_figures?: MechanismFigure[]
  /** 论文调研。旧快照没有该字段。 */
  papers?: PaperScoutResult | null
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
