export type ResearchField = 'question' | 'context' | 'hypothesis' | 'comparison' | 'metric' | 'constraints' | 'open_questions'
export type ResearchDraft = {
  version: number
  fields: Record<ResearchField, { value: string; revision: number; pinned: boolean; source: 'user' | 'assistant' | 'seed'; source_id?: string | null }>
  changes: { id: string; version: number; actor: 'user' | 'assistant'; fields: Partial<Record<ResearchField, { before: string; after: string }>>; reason: string; at: string }[]
  suggestions: { id: string; field: ResearchField; value: string; reason: string; source_id?: string | null }[]
  conflicts: ResearchField[]
}

export type StudyScalar = string | number | boolean
export type StudySpec = {
  domain: 'bandit' | 'coverage'
  title: string
  question: string
  method?: string | null
  baseline?: string | null
  purpose: 'exploration' | 'evaluation'
  settings: Record<string, StudyScalar>
  rationale?: string
  references?: string[]
}

export type ResearchEntryState = {
  researchSample?: { domain: StudySpec['domain']; experimentId?: string }
}

export type StudyReview = {
  blockers: string[]
  metric?: string | null
  metric_label?: string
  unit?: string
  metric_definition?: string
  estimated_seconds?: number | null
  settings: Record<string, StudyScalar>
  settings_labels: Record<string, string>
  choices: { id: string; label: string; description?: string; available: boolean }[]
  methods: Record<string, { label: string; description?: string; available: boolean }>
  conditions: { environment: string; ordering: string; feedback: string; held_constant: string; limitation: string }
  holdout_note: string
}

export type StudyPreparation = {
  files: string[]
  source_hash: string
  evaluator_hash: string
  diff: string
  entrypoint: string
  source_ref: string
  baseline_ref: string | null
  method_ref: string | null
  changes: string
  validation: string
  budget: { device: string; timeout_seconds: number }
}

export type StudyResult = {
  domain: StudySpec['domain']
  purpose: StudySpec['purpose']
  metric: string
  metric_label?: string
  metric_definition?: string
  unit: string
  protocol_hash: string
  repeats: number
  axis_label: string
  change_point?: number | null
  elapsed_seconds: number
  methods: { id: string; label: string; mean: number; sd: number; interval_95_approx: [number, number]; mean_interval_width?: number }[]
  samples: { x: number; values: Record<string, number> }[]
  comparison: { delta: number; interval_95_approx: [number, number]; outcome: string; summary: string; scope: string; nominal_target: number | null }
  evidence: { step_id: string; stream: 'stdout'; sha256: string }
  evidence_line: number
}

export type StudyRun = {
  id: string
  attempt: number
  status: string
  plan_version: number
  plan_hash: string
  blockers: string[]
  stage: string
  command: string[]
  python_version?: string | null
  command_seconds: number
  preflight_seconds: number
  can_recover: boolean
  can_cancel: boolean
  active_seconds: number
  error?: string | null
  evidence_missing: boolean
  executed_step_id?: string | null
  result: StudyResult | null
}

export type StudyVersion = {
  revision: number
  spec: StudySpec
  review: StudyReview
  preparation: StudyPreparation | null
  research_version: number
  message_id: string | null
  runs: StudyRun[]
  differences: Partial<Record<ResearchField, { before: string; after: string }>>
}

export type ResearchExperiment = { id: string; status: string; revision: number; created_at: string; versions: StudyVersion[] }
export type ResearchExperimentsView = {
  experiments: ResearchExperiment[]
  examples: { id: StudySpec['domain']; spec: StudySpec; review: StudyReview }[]
  budget: { attempts: number; max_attempts: number; seconds: number; max_seconds: number }
}
