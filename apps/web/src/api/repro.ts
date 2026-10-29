import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'

export type ReproStatus =
  | 'pending' | 'preparing' | 'running' | 'needs_user' | 'blocked' | 'done' | 'failed' | 'cancelled' | 'stale'

export interface ReproOption { value: string; label: string }
export interface ReproQuestion {
  id: string
  kind: 'choice' | 'text' | 'path' | 'secret' | 'confirm' | 'scale'
  topic: string
  question: string
  why?: string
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
  tail?: string
  diagnosis?: ReproDiagnosis
  started: number
  finished?: number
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
export type ReproTimelineItem =
  | { type: 'stage'; stage: string; stage_zh: string; note: string; ts: number }
  | { type: 'note'; kind: string; text: string; ts: number }
  | { type: 'assistant'; text: string; reasoning?: string; tool_calls: { id: string; name: string; args: string }[]; ts: number }
  | { type: 'tool'; call_id: string; name: string | null; result: string; ts: number }
  | { type: 'approval'; approval_id: string; reason: string; tool: string; ts: number }
  | { type: 'approval_decided'; approval_id: string; outcome: string; ts: number }

export interface ReproComparisonRow {
  metric: string; paper: number | null; ours: number | null; delta: number | null; within_tol: boolean | null; setting?: string | null
}
export interface ReproRun {
  id: string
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
  session_id?: string | null
  usage?: { prompt: number; completion: number; cache_hit: number; cache_miss: number; requests: number; cache_hit_rate: number | null }
  cost_usd?: number | null
  cost_cny?: number
  pending_questions: ReproQuestion[]
  error?: string | null
  last_text?: string | null
  readonly?: boolean
  steps?: ReproStep[]
  timeline?: ReproTimelineItem[]
  questions?: ReproQuestion[]
  fixes?: ReproFix[]
  diagnoses?: ReproDiagnosis[]
  env?: Record<string, unknown>
  comparison?: { rows: ReproComparisonRow[]; summary: string; scale_note?: string | null } | null
  summary?: string | null
  report_md?: string | null
  loaded_skills?: string[]
}

export const reproKeys = {
  list: () => ['repro', 'runs'] as const,
  run: (id: string) => ['repro', 'run', id] as const,
}

export const ACTIVE: ReproStatus[] = ['pending', 'preparing', 'running']

export function useReproRuns() {
  return useQuery({
    queryKey: reproKeys.list(),
    queryFn: () => api<{ workspace_root_configured: boolean; workspace_root?: { configured: string | null; effective: string | null; fallback: boolean; note: string | null }; items: ReproRun[] }>('/repro/runs'),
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

export interface CreateReproInput { repo_url: string; paper_ref?: string; notes?: string; mode: 'reproduce' | 'diagnose' }

export function useCreateRepro() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (input: CreateReproInput) => api<ReproRun>('/repro/runs', { method: 'POST', body: JSON.stringify(input) }),
    onSuccess: (run) => {
      client.setQueryData(reproKeys.run(run.id), run)
      void client.invalidateQueries({ queryKey: reproKeys.list() })
    },
  })
}

function useRunAction<T>(path: (id: string) => string, body: (input: T) => unknown) {
  const client = useQueryClient()
  return useMutation({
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
  return useRunAction<string>((id) => `/repro/runs/${encodeURIComponent(id)}/continue`, (text) => ({ text }))
}

export function useCancelRepro() {
  return useRunAction<null>((id) => `/repro/runs/${encodeURIComponent(id)}/cancel`, () => ({}))
}

export interface RootRepairResult { ok: boolean; root: string; message: string; backup?: string | null; rolled_back?: boolean; steps?: { step: string; cmd: string; exit: number | null; output: string }[] }

/** dsh-style ACL repair of the configured workspace root (Windows). dry_run returns the exact commands. */
export function useRootRepair() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (input: { path: string; dry_run?: boolean; confirm?: boolean }) =>
      api<RootRepairResult & { plan?: string[] }>('/repro/workspace-root/repair', { method: 'POST', body: JSON.stringify(input) }),
    onSuccess: (_r, input) => { if (!input.dry_run) void client.invalidateQueries({ queryKey: reproKeys.list() }) },
  })
}
