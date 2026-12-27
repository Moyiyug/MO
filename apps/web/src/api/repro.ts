import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ExperimentDesign, ExperimentReview } from '@/types/experimentDesign'

import { api, getApiBaseUrl, MOError } from './client'

export type ReproStatus =
  | 'pending' | 'preparing' | 'running' | 'needs_user' | 'blocked' | 'done' | 'failed' | 'cancelled' | 'stale'
  | 'awaiting_approval' | 'approved' | 'interrupted'

export type ReproAction = 'approve_plan' | 'execute' | 'revise_design' | 'revise_environment' | 'recover' | 'answer' | 'continue' | 'cancel'
export type ReproApprovalMode = 'review_each' | 'reviewed_plan'
export interface ReproRequestReceipt {
  request_id: string; action: 'continue' | 'revise_design'; source_run_id: string; run_id: string; round: number | null
}

export interface ReproSourcePreview {
  preview_id: string; display_name: string; manifest_hash: string; total_bytes: number
  entry_count?: number; excluded_count?: number; commit?: string | null
  entries: { path: string; type: 'directory' | 'file'; size?: number; sha256?: string }[]
}
export interface ReproSourceSnapshot extends Omit<ReproSourcePreview, 'preview_id'> { source_id: string }
export interface ReproPlan {
  version: number; hash: string; source_id?: string; source_manifest_hash?: string; notes?: string
  target?: ReproVerificationTarget | null
  minimum_validation?: { status: 'proposed' | 'needs_input'; inputs: string[]; warnings?: string[]; reason?: string; expected_output?: string[] }
  authorization: Record<string, unknown> & { approval_mode?: ReproApprovalMode }
  repository?: { readme_commands?: string[]; entrypoints?: string[]; open_questions?: string[] }
  environment?: {
    python?: { executable: string; version: string } | null
    os?: { system?: string; arch?: string }
    profile?: { id?: string; unsupported?: string[] } | null
    workspace_venv?: { manifest_hash: string } | null
    dependency_verification?: { step_id: string } | null
    unsupported?: string[]
    dependencies?: { resolution_status?: string; gpu_support?: 'cpu_supported' | 'gpu_required' | 'conflicting' | 'unknown'; requirements?: { name: string; specifier?: string }[]; unresolved?: { reason?: string; code?: string; source?: string }[] }
  }
  source_commit?: string | null
  blockers: string[]
  scope?: string
  limitations?: string[]
  experiment_design?: ExperimentDesign | null
  experiment_review?: ExperimentReview | null
  previous_run_id?: string
  recovery?: { reason: string; workspace_reused: boolean; previous_status: ReproStatus; previous_cost_usd: number | null; previous_requests?: number; previous_active_s?: number }
}

export interface ReproOption { value: string; label: string }
export interface ReproLogRef { path: string; sha256: string }
export interface ReproObservation {
  id: string; metric: string; value: number; unit: 'number' | 'percent'; step_id: string
  line: number; text?: string; stream: 'stdout'; log: ReproLogRef
}
export type ReproVerificationTarget = ({ cmd: string; argv?: never } | { cmd?: never; argv: string[] }) & {
  kind: 'readme_example' | 'test_suite'; description: string; source_ref: string; source_files: string[]; cwd?: string
  expected_exit_code?: number; setting?: string | null
  test_framework?: 'pytest' | 'unittest' | null
  metrics?: { name: string; value: number; tolerance?: number; unit?: 'number' | 'percent'; stdout_line?: number | null }[]; stdout_regex?: string
}
export interface ReproQuestion {
  id: string
  kind: 'choice' | 'text' | 'path' | 'secret' | 'confirm' | 'scale'
  topic: string
  question: string
  why?: string
  command?: string
  options: ReproOption[]
  default?: string | null
  blocking?: boolean
  remember?: string
  round: number
  answer: unknown
  answer_display?: string
}
export interface ReproStep {
  id: string
  seq: number
  stage: string
  kind: string
  command: string
  purpose?: string
  status: 'running' | 'verified' | 'failed'
  exit_code?: number | null
  outcome?: string | null
  verified?: boolean
  checks?: Record<string, boolean>
  metrics?: Record<string, number>
  observations?: ReproObservation[]
  logs?: Partial<Record<'stdout' | 'stderr', ReproLogRef>>
  target_checks?: Record<string, boolean>
  cwd?: string
  argv?: string[] | null
  tail?: string
  diagnosis?: ReproDiagnosis
  started: number
  finished?: number
  last_output_at?: number | null
}
export interface ReproFix { id: string; kind: string; change: string; reason?: string; rollback_cmd?: string | null; stage: string }
export interface ReproDiagnosis {
  category: string
  confidence: number
  evidence_lines: string[]
  suggested_fixes: { action: string; risk: string; rollback: string }[]
  cmd?: string
  stage?: string
  auto?: boolean
}
export interface ReproRecoveryState {
  category: string
  stage: string
  step_id: string
  attempts_remaining: number
  options: { id: string; label: string; reason: string; requires_approval: boolean; changes: string[] }[]
  cache_missing?: string[]
  decision?: string
}
export type ReproTimelineItem =
  | { type: 'stage'; stage: string; stage_zh: string; note: string; ts: number }
  | { type: 'note'; kind: string; text: string; ts: number }
  | { type: 'assistant'; text: string; reasoning?: string; tool_calls?: { id: string; name: string; args: string }[]; ts: number }
  | { type: 'tool'; call_id: string; name: string | null; result: string; ts: number }
  | { type: 'approval'; approval_id: string; reason: string; tool: string; ts: number; call_id?: string | null; kind?: string; detail?: { command?: string; argv?: string[]; cwd?: string; effect?: string; scope?: string; url?: string; path?: string; purpose?: string; network?: string[] } }
  | { type: 'approval_decided'; approval_id: string; outcome: string; ts: number }

export interface ReproComparisonRow {
  metric: string; paper: number | null; ours: number | null; delta: number | null; within_tol: boolean | null; setting?: string | null
  observation_id?: string | null; evidence?: ReproObservation | null; unit?: string; note?: string
}
export type ReproTargetMetric = Pick<ReproComparisonRow, 'metric' | 'paper' | 'ours' | 'unit' | 'evidence' | 'within_tol'>
export interface ReproRun {
  id: string
  allowed_actions?: ReproAction[]
  required_inputs?: { action: ReproAction; field: string; reason: string }[]
  request_receipt?: ReproRequestReceipt
  project_id: string
  title: string
  repo_url: string
  paper_ref: string | null
  mode: 'reproduce' | 'diagnose'
  status: ReproStatus
  stage: string
  stage_zh?: string
  visited?: string[]
  verdict: string | null
  verdict_zh?: string
  rounds: number
  question_rounds: number
  started: number
  finished?: number | null
  active_s?: number
  observed_at?: string
  timer_running?: boolean
  session_id?: string | null
  usage?: { prompt: number; completion: number; cache_hit: number; cache_miss: number; requests: number; cache_hit_rate: number | null }
  cost_usd?: number | null
  cost_cny?: number
  pending_questions: ReproQuestion[]
  error?: string | null
  error_code?: string | null
  last_text?: string | null
  readonly?: boolean
  recoverable?: boolean
  can_recover?: boolean
  recovery_candidate_id?: string
  revision_candidate_id?: string
  recovery_state?: ReproRecoveryState | null
  can_revise_environment?: boolean
  plan?: ReproPlan | null
  attempt?: number
  preflight?: Record<string, unknown>
  unavailable_evidence?: string[]
  evidence_notice?: string
  steps?: ReproStep[]
  timeline?: ReproTimelineItem[]
  questions?: ReproQuestion[]
  fixes?: ReproFix[]
  diagnoses?: ReproDiagnosis[]
  env?: Record<string, unknown>
  comparison?: { rows: ReproComparisonRow[]; summary: string; scale_note?: string | null } | null
  target_metrics?: ReproTargetMetric[]
  summary?: string | null
  report_md?: string | null
  loaded_skills?: string[]
  verification_target?: ReproVerificationTarget | null
  verification?: { target_verified?: boolean; kind?: string; description?: string; source_ref?: string; step_id?: string | null; reason?: string | null }
}

export const reproKeys = {
  list: () => ['repro', 'runs'] as const,
  run: (id: string) => ['repro', 'run', id] as const,
}

export const ACTIVE: ReproStatus[] = ['pending', 'preparing', 'running']

export interface ReproHistoryQuery { limit?: number; cursor?: string; q?: string; status?: ReproStatus }
export interface ReproWorkspaceRoot {
  configured: string | null; effective: string | null; fallback: boolean; note: string | null; auto_repair?: boolean
}
export interface ReproHistoryPage {
  workspace_root_configured: boolean
  workspace_root?: ReproWorkspaceRoot
  items: ReproRun[]
  next_cursor?: string | null
}
export function useReproRuns(input: ReproHistoryQuery = {}, { forceRefresh = false } = {}) {
  const params = new URLSearchParams()
  Object.entries(input).forEach(([key, value]) => { if (value !== undefined && value !== '') params.set(key, String(value)) })
  return useQuery({
    queryKey: params.size ? [...reproKeys.list(), input] : reproKeys.list(),
    refetchOnMount: forceRefresh ? 'always' : true,
    queryFn: ({ signal }) => api<ReproHistoryPage>(`/repro/runs${params.size ? `?${params}` : ''}`, { signal }),
    refetchInterval: (q) => (q.state.data?.items.some((r) => ACTIVE.includes(r.status)) ? 3_000 : false),
  })
}

export function useReproRun(id: string | undefined) {
  return useQuery({
    queryKey: reproKeys.run(id ?? ''),
    queryFn: () => api<ReproRun>(`/repro/runs/${encodeURIComponent(id ?? '')}`),
    enabled: Boolean(id),
    refetchInterval: (q) => (q.state.data && !ACTIVE.includes(q.state.data.status) ? false : 1_500),
  })
}

export function useDeleteReproHistory() {
  const client = useQueryClient()
  return useMutation({
    retry: false,
    mutationFn: (id: string) => api<{ deleted_run_ids: string[] }>(`/repro/runs/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    onSuccess: async ({ deleted_run_ids }) => {
      for (const id of deleted_run_ids) client.removeQueries({ queryKey: reproKeys.run(id) })
      const deleted = new Set(deleted_run_ids)
      client.setQueriesData<ReproHistoryPage>({ queryKey: reproKeys.list() }, (page) => page && ({
        ...page, items: page.items.filter((run) => !deleted.has(run.id)),
      }))
      await client.invalidateQueries({ queryKey: reproKeys.list() })
    },
  })
}

export interface CreateReproInput {
  repo_url?: string; source_id?: string; paper_ref?: string; notes?: string; mode: 'reproduce' | 'diagnose'
  approval_mode?: ReproApprovalMode; verification_target?: ReproVerificationTarget; experiment_design?: ExperimentDesign
  propose_minimum?: boolean
}

export function usePreviewReproSource() {
  return useMutation({ retry: false, mutationFn: (input: { path: string } | { repo_url: string }) =>
    api<ReproSourcePreview>('/repro/sources/preview', { method: 'POST', body: JSON.stringify(input) }, undefined, 120_000) })
}

export function useImportReproSource() {
  return useMutation({ retry: false, mutationFn: (input: { preview_id: string; manifest_hash: string }) =>
    api<ReproSourceSnapshot>('/repro/sources/import', { method: 'POST', body: JSON.stringify(input) }, undefined, 120_000) })
}

export function useCreateRepro() {
  const client = useQueryClient()
  return useMutation({
    retry: false,
    mutationFn: (input: CreateReproInput) => api<ReproRun>('/repro/runs', { method: 'POST', body: JSON.stringify(input) }, undefined, 120_000),
    onSuccess: (run) => {
      client.setQueryData(reproKeys.run(run.id), run)
      void client.invalidateQueries({ queryKey: reproKeys.list() })
    },
  })
}

function useRunAction<T>(path: (id: string) => string, body: (input: T) => unknown) {
  const client = useQueryClient()
  return useMutation({
    retry: false,
    mutationFn: ({ id, input }: { id: string; input: T }) =>
      api<ReproRun>(path(id), { method: 'POST', body: JSON.stringify(body(input)) }),
    onSuccess: (run) => {
      if (run && typeof run === 'object' && 'id' in run) client.setQueryData(reproKeys.run(run.id), run)
      void client.invalidateQueries({ queryKey: ['repro'] })
    },
  })
}

export function useAnswerRepro() {
  return useRunAction<Record<string, unknown>>((id) => `/repro/runs/${encodeURIComponent(id)}/answers`, (answers) => ({ answers }))
}

export function useContinueRepro() {
  return useRunAction<string | { text: string; client_request_id: string }>((id) => `/repro/runs/${encodeURIComponent(id)}/continue`,
    (input) => typeof input === 'string' ? { text: input } : input)
}

export function getReproRequestReceipt(id: string, requestId: string) {
  return api<{ receipt: ReproRequestReceipt | null }>(`/repro/runs/${encodeURIComponent(id)}/requests/${encodeURIComponent(requestId)}`)
}

export function useCancelRepro() {
  return useRunAction<null>((id) => `/repro/runs/${encodeURIComponent(id)}/cancel`, () => ({}))
}

export interface ReproPlanDecision { plan_version: number; plan_hash: string }
export interface ReproDesignRevision extends ReproPlanDecision { request_id: string; experiment_design: ExperimentDesign }
export function useReviseReproDesign() {
  return useRunAction<ReproDesignRevision>((id) => `/repro/runs/${encodeURIComponent(id)}/plan/revise-design`, (input) => input)
}
export function useApproveReproPlan() {
  return useRunAction<ReproPlanDecision>((id) => `/repro/runs/${encodeURIComponent(id)}/plan/approve`, (input) => input)
}
export function useExecuteRepro() {
  return useRunAction<ReproPlanDecision>((id) => `/repro/runs/${encodeURIComponent(id)}/execute`, (input) => input)
}
export function useReviseReproEnvironment() {
  return useRunAction<ReproPlanDecision>((id) => `/repro/runs/${encodeURIComponent(id)}/plan/revise-environment`, (input) => input)
}
export function useRecoverRepro() {
  return useRunAction<ReproPlanDecision>((id) => `/repro/runs/${encodeURIComponent(id)}/recover`, (input) => input)
}
export function reproBundleUrl(id: string) {
  return `${getApiBaseUrl()}/repro/runs/${encodeURIComponent(id)}/bundle`
}
export function reproLogUrl(id: string, step: string, stream = 'stdout') {
  return `${getApiBaseUrl()}/repro/runs/${encodeURIComponent(id)}/steps/${encodeURIComponent(step)}/logs/${encodeURIComponent(stream)}`
}

/** Text evidence uses the same controlled endpoint and Query cache as run details. */
export function useReproLog(id: string, step: string, stream: 'stdout' | 'stderr', enabled: boolean) {
  return useQuery({
    queryKey: [...reproKeys.run(id), 'log', step, stream], enabled, retry: false, staleTime: Infinity,
    queryFn: async ({ signal }) => {
      const response = await fetch(reproLogUrl(id, step, stream), { signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]) })
      if (!response.ok) throw new MOError(response.status, response.status === 404 ? 'EVIDENCE_UNAVAILABLE' : 'LOG_READ_FAILED', '日志读取失败')
      return response.text()
    },
  })
}

export interface RootRepairResult { ok: boolean; root: string; message: string; backup?: string | null; rolled_back?: boolean; steps?: { step: string; cmd: string; exit: number | null; output: string }[] }

/** dsh-style ACL repair of the configured workspace root (Windows). dry_run returns the exact commands. */
export function useRootRepair(path: string) {
  const client = useQueryClient()
  return useMutation({
    mutationKey: ['repro', 'root-repair', path],
    gcTime: Infinity,
    retry: false,
    mutationFn: (input: { path: string; dry_run?: boolean; confirm?: boolean }) =>
      api<RootRepairResult & { plan?: string[] }>('/repro/workspace-root/repair', { method: 'POST', body: JSON.stringify(input) }),
    onSuccess: (_r, input) => { if (!input.dry_run) void client.invalidateQueries({ queryKey: reproKeys.list() }) },
  })
}

export function useWorkspaceAutoRepair(path: string) {
  const client = useQueryClient()
  return useMutation({
    mutationKey: ['repro', 'workspace-auto-repair', path],
    gcTime: Infinity,
    retry: false,
    mutationFn: (enabled: boolean) => api<{ ok: boolean; workspace_root?: ReproWorkspaceRoot }>('/repro/workspace-root/repair', {
      method: 'POST', body: JSON.stringify({ path, confirm: true, auto_repair: enabled }),
    }),
    onSuccess: async ({ workspace_root }) => {
      if (workspace_root?.configured === path && typeof workspace_root.auto_repair === 'boolean') {
        client.setQueryData<ReproHistoryPage>(reproKeys.list(), (page) =>
          page?.workspace_root?.configured === path ? { ...page, workspace_root } : page)
      }
      await client.invalidateQueries({ queryKey: reproKeys.list() })
    },
  })
}
