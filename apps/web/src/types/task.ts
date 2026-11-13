import type { OutputLanguage, TaskStatus } from './enums'

export interface TaskPermissions {
  allow_web_search: boolean
  allow_repo_clone: boolean
  allow_smoke_test: boolean
  allow_dependency_install: boolean
  has_gpu: boolean
  max_runtime_minutes: number
}

export type ResearchMode = 'repo' | 'paper_only'

export interface TaskCreateRequest {
  goal: string
  /** F-015：可选；留空则由 RepoDiscovery 自动发现热门相关仓库 */
  repo_urls?: string[]
  paper_urls?: string[]
  output_language?: OutputLanguage
  template?: string | null
  permissions?: TaskPermissions
  research_mode?: ResearchMode
  proposal_id?: string | null
  research_contract?: Record<string, unknown>
}

export interface TaskBlocking {
  kind: 'step_approval' | 'replan' | 'report_recovery' | 'failure'
  reason_code?: string | null
  reason?: string | null
  node?: string | null
  since?: string | null
  required_action?: string | null
  interrupt_id?: string | null
  approval_scope?: StepApprovalScope | null
  approval_unavailable_reason?: string | null
}

export interface StepApprovalScope {
  version: 1
  action: 'smoke_test' | 'repo_clone' | 'embedding_cache' | 'repo_ingest_retry' | 'index_expansion' | 'repo_ingest_window'
  fingerprint: string
  consequences: string
  targets: Array<{
    repo_url: string
    command?: string | null
    attempt_id?: string | null
    input_fingerprint?: string | null
    reason_code?: string | null
    chunks_added?: number | null
    seconds_added?: number | null
  }>
}

export interface TaskResponse {
  task_id: string
  goal: string
  status: TaskStatus
  repo_urls: string[]
  paper_urls: string[]
  output_language: OutputLanguage
  template: string | null
  permissions: TaskPermissions
  research_mode?: ResearchMode
  proposal_id?: string | null
  research_contract?: Record<string, unknown>
  created_at: string
  updated_at: string
  blocking?: TaskBlocking | null
  execution_context?: TaskExecutionContext | null
}

export interface TaskExecutionContext {
  interrupt_id: string
  expected_plan_version: number
  expected_input_fingerprint: string
}

export interface TaskCreateResponse {
  task_id: string
  status: TaskStatus
}

export interface TaskPageResponse {
  items: TaskResponse[]
  total: number
  limit: number
  offset: number
}

export interface TaskBulkDeleteResponse {
  deleted_task_ids: string[]
  skipped_task_ids: string[]
}

export const DEFAULT_PERMISSIONS: TaskPermissions = {
  allow_web_search: false,
  allow_repo_clone: true,
  allow_smoke_test: false,
  allow_dependency_install: false,
  has_gpu: false,
  max_runtime_minutes: 30,
}
