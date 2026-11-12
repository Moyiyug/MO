import type { Lens, LensSnapshot } from './learningPreferences'

/** Notebook (= Agent conversation) sources, notes and task options. */

export type NotebookSourceKind = 'task' | 'repo' | 'url' | 'text' | 'file' | 'note' | 'paper'

export interface NotebookSource {
  id: string
  notebook_id: string
  /** Visible citation prefix, e.g. "S2" */
  ref: string
  ordinal: number
  kind: NotebookSourceKind
  title: string
  status: 'ready' | 'failed'
  enabled: boolean
  /** Internal only — never rendered. */
  task_id: string | null
  task_status: string | null
  url: string | null
  mime_type: string | null
  char_count: number
  chunk_count: number
  error_message: string | null
  /** Repo sources: 'task_analysis' (reused MO analysis) | 'github' */
  origin?: string | null
  /** Paper sources: bibliographic info (pages null when only the abstract could be read). */
  paper?: NotebookPaperInfo | null
  /** Set when an add request matched a source already in the notebook. */
  duplicate?: boolean
  created_at: string
  updated_at: string
}

export interface ChunkMeta {
  section?: string
  path?: string
  start_line?: number
  end_line?: number
  symbol?: string
  language?: string
  title?: string
  snippet_lines?: [number, number]
  [key: string]: unknown
}

export interface NotebookSourceChunk {
  id: string
  ref: string
  chunk_index: number
  text: string
  meta?: ChunkMeta
}

export interface NotebookSourceFile {
  path: string
  language: string
  text: string
  start_line: number
  truncated: boolean
  complete: boolean
}

export interface RepoTreeNode {
  key: string
  kind: 'overview' | 'call_path' | 'file' | 'readme' | 'design' | 'params' | 'modules' | 'paper' | 'other'
  label: string
  group: string
  enabled: boolean
  refs: string[]
  path: string | null
  role: string | null
  is_entry: boolean
  symbols: string[]
  callers: string[]
  callees: string[]
}

export interface RepoTree {
  source_id: string
  ref: string
  title: string
  origin: string | null
  nodes: RepoTreeNode[]
}

export interface RepoOption {
  repo_url: string
  repo_name: string
  /** Internal only — never rendered. */
  task_id: string
  task_title: string
  analyzed_at: string | null
  has_call_paths: boolean
}

export interface NotebookSettings {
  goal: string
  level: 'beginner' | 'intermediate' | 'expert'
  focus: string
  chat_mode: 'default' | 'tutor'
  response_length: 'shorter' | 'default' | 'longer'
  guided?: boolean
  /** Present on reads. Omitted by a patch that does not change the lens. */
  lens?: Lens
  /** dsh-style reasoning effort for agent turns; sticky per conversation. */
  thinking?: ThinkingChoice
}

export type ThinkingChoice = 'auto' | 'off' | 'low' | 'high' | 'max'

export interface NotebookSettingsResponse extends NotebookSettings {
  lens: Lens
  revision: number
}

export interface NotebookGuide {
  title: string
  summary: string
  source_count: number
  enabled_count: number
  read_first: { path: string; reason: string; ref: string | null }[]
  questions: string[]
  has_repo: boolean
}

export type StudioKind = 'study_guide' | 'principles' | 'call_paths' | 'glossary' | 'faq' | 'quiz' | 'practices'
export type StudioIntent = 'experiment' | 'repository'

export interface CallPathGraph {
  paths: {
    title: string
    ref: string
    repo: string
    steps: { order: number; title: string; symbol: string | null; path: string | null; ref: string | null }[]
  }[]
}

/** Structured call-path graph (v2), validated server-side against the cited source chunks. */
export type CallNodeKind = 'entry' | 'step' | 'branch' | 'loop' | 'inferred' | 'output'
export type CallEdgeKind = 'call' | 'branch' | 'loop_back' | 'return'

export interface CallSnippet {
  ref: string
  file: string | null
  start: number
  end: number
  focus: number
  lines: { n: number; t: string }[]
}

export interface CallNode {
  id: string
  kind: CallNodeKind
  title: string
  symbol: string | null
  file: string | null
  line_start: number | null
  line_end: number | null
  layer: string | null
  parent: string | null
  refs: string[]
  desc: string
  debug_tip: string | null
  inferred: boolean
  snippet: CallSnippet | null
}

export interface CallEdge {
  from: string
  to: string
  kind: CallEdgeKind
  label: string | null
  auto?: boolean
  /** the caller's code never mentions the callee: kept, drawn dashed */
  inferred?: boolean
}

export interface CallPath {
  id: string
  title: string
  summary: string | null
  refs: string[]
  nodes: CallNode[]
  edges: CallEdge[]
  files: string[]
  stats: { steps: number; files: number; loops: number; branches: number; inferred: number; citations: number }
}

export interface CallGraph {
  version: 2
  origin: 'model' | 'fallback'
  fallback?: 'linear'
  /** Set when the structured pass failed after retries and the chain comes from the guide. */
  partial?: string
  summary: string | null
  refs: string[]
  paths: CallPath[]
  issues: string[]
}

export interface QuizItem {
  id: string
  type: 'choice' | 'order' | 'fill' | 'short'
  question: string
  code: string | null
  code_ref: string | null
  options: string[]
  answer: string | string[]
  explanation: string
  refs: string[]
  concept?: string | null
}

export interface GlossaryItem {
  id: string
  term: string
  category?: string | null
  explanation: string
  location: string
  refs: string[]
}

/** Per-notebook mastery of one concept; shared by flashcards, quiz and guided learning. */
export interface ConceptMastery {
  concept_key: string
  term: string
  status: 'mastered' | 'review'
  attempts: number
  mastered_count: number
  review_count: number
  last_source: string | null
  last_note_id: string | null
  last_seen: string
}

export interface ConceptMasteryUpdate {
  term: string
  status: 'mastered' | 'review'
  source?: 'flashcard' | 'quiz' | 'guided'
  note_id?: string | null
}

export interface NoteMeta {
  stage?: 'collecting' | 'generating' | 'checking' | 'done' | 'failed'
  stage_label?: string
  focus?: string
  intent?: StudioIntent | null
  source_count?: number
  quality?: { citations?: number; warning?: string; dropped_refs?: string[] }
  graph?: CallPathGraph
  callgraph?: CallGraph | null
  quiz?: QuizItem[]
  glossary?: GlossaryItem[]
  progress?: { answers?: Record<string, string> }
  error?: string
}

export interface NotebookSourceDetail extends NotebookSource {
  chunks: NotebookSourceChunk[]
  summary: string | null
}

export type NotebookSourceCreate =
  | { kind: 'task'; task_id: string }
  | { kind: 'repo'; url?: string; task_id?: string }
  | { kind: 'url'; url: string; title?: string }
  | { kind: 'text'; text: string; title?: string }
  | { kind: 'paper'; url: string }

export interface NotebookNote {
  id: string
  notebook_id: string
  title: string
  content: string
  origin: 'manual' | 'message' | 'studio'
  kind?: StudioKind | null
  status?: 'ready' | 'generating' | 'failed'
  meta?: NoteMeta
  source_message_id: string | null
  evidence_ids: string[]
  created_at: string
  updated_at: string
}

export interface NotebookSummary {
  id: string
  title: string
  status: string
  source_count: number
  note_count: number
  message_count: number
  task_titles: string[]
  kind?: string
  created_at: string
  updated_at: string
}

export interface NotebookPage {
  items: NotebookSummary[]
  total: number
}

export interface TaskOption {
  /** Internal only — never rendered. */
  task_id: string
  title: string
  goal: string
  status: string
  updated_at: string | null
  has_report: boolean
}

export type GuidedLevel = 'intro' | 'mainline' | 'modify'
export type GuidedPhase = 'planning' | 'ready' | 'teaching' | 'checking' | 'answered' | 'revealed' | 'done' | 'failed'
export type GuidedStepStatus = 'pending' | 'current' | 'mastered' | 'weak' | 'skipped'

export interface GuidedCode {
  ref: string
  path: string
  start_line: number
  end_line: number
  text: string
}

export interface GuidedStep {
  index: number
  concept: string
  title: string
  objective: string
  anchors: string[]
  status: GuidedStepStatus
  mastery: { status: 'mastered' | 'review'; score: number } | null
}

export interface GuidedLesson {
  concept: string
  conclusion: string
  points: string[]
  code: GuidedCode | null
  code_note: string
  details: string
  refs: string[]
}

export interface GuidedCheck {
  question: string
  kind: string
  options: string[]
  code: string | null
  code_ref: string | null
  refs: string[]
  reference_answer?: string
  rubric?: string[]
}

export interface GuidedHint {
  t?: number
  level: number
  text: string
  refs: string[]
  code?: GuidedCode | null
}

export interface GuidedFeedback {
  t?: number
  answer: string
  verdict: 'correct' | 'partial' | 'incorrect'
  score: number
  text: string
  missing: string[]
}

export interface GuidedSummaryItem {
  concept: string
  title: string
  anchors: string[]
  attempts: number
  takeaway: string | null
  misconceptions: string[]
}

export interface GuidedSession {
  id: string
  status: 'active' | 'completed' | 'abandoned'
  goal: string
  level: GuidedLevel
  level_label: string
  phase: GuidedPhase
  busy: 'plan' | 'teach' | 'grade' | 'aside' | 'hint' | 'reveal' | null
  error: string | null
  current_step: number
  steps: GuidedStep[]
  lesson: GuidedLesson | null
  check: GuidedCheck | null
  attempts: number
  hint_level: number
  hints: GuidedHint[]
  feedback: GuidedFeedback[]
  asides: { t?: number; question: string; answer: string; refs: string[] }[]
  remediation: { reason: string; answer: string; explanation: string; fix: string; takeaway: string } | null
  summary: { mastered: GuidedSummaryItem[]; weak: GuidedSummaryItem[]; skipped: GuidedSummaryItem[]; review_cards: number; total: number } | null
  updated_at: string
  /** Frozen at session start. Null means this route was recorded before lenses. */
  preference_snapshot?: LensSnapshot | null
}

export interface GuidedState {
  session: GuidedSession | null
  weak_concepts: ConceptMastery[]
  suggested_goal: string
}

export type GuidedActionName = 'begin' | 'retry' | 'next' | 'skip' | 'hint' | 'reveal' | 'answer' | 'restart'

export interface NotebookPaperInfo {
  paper_key?: string
  arxiv_id?: string | null
  authors?: string[]
  year?: string | number | null
  pages?: number | null
  abstract_only?: boolean
}

export interface DiscoverItem {
  kind: 'repo' | 'paper'
  key: string
  title: string
  url: string | null
  add_ref: string
  reason?: string
  score: number
  in_notebook?: boolean
  // repo
  stars?: number
  language?: string | null
  description?: string
  // paper
  authors?: string[]
  year?: number | null
  venue?: string | null
  cited_by?: number | null
  role?: string
  fulltext?: boolean
}

export interface DiscoverRun {
  id: string
  goal: string
  status: 'running' | 'done' | 'failed'
  stage?: string
  created_at: string
  kinds?: string[]
  repos: DiscoverItem[]
  papers: DiscoverItem[]
  notes?: string[]
  elapsed_ms?: number
}

export interface BatchAddResult {
  added: number
  results: { ref: string; ok: boolean; source?: NotebookSource; error?: string; detail?: string }[]
}
