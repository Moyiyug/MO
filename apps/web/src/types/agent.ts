/** Mirror of apps/api/mo_api/models/agent.py (PRD F-016/F-017). */

import type { LensSnapshot } from './learningPreferences'

export type ConversationStatus =
  | 'idle'
  | 'responding'
  | 'waiting_user'
  | 'failed'
  | 'archived'

export const CONVERSATION_STATUSES = [
  'idle',
  'responding',
  'waiting_user',
  'failed',
  'archived',
] as const satisfies readonly ConversationStatus[]

export type MessageRole = 'user' | 'assistant' | 'tool' | 'system'

export const MESSAGE_ROLES = [
  'user',
  'assistant',
  'tool',
  'system',
] as const satisfies readonly MessageRole[]

export type TurnStatus =
  | 'accepted'
  | 'running'
  | 'waiting_user'
  | 'completed'
  | 'failed'

export const TURN_STATUSES = [
  'accepted',
  'running',
  'waiting_user',
  'completed',
  'failed',
] as const satisfies readonly TurnStatus[]

export type ToolCallStatus =
  | 'proposed'
  | 'waiting_user'
  | 'running'
  | 'completed'
  | 'failed'
  | 'rejected'

export const TOOL_CALL_STATUSES = [
  'proposed',
  'waiting_user',
  'running',
  'completed',
  'failed',
  'rejected',
] as const satisfies readonly ToolCallStatus[]

export type ApprovalStatus = 'waiting_user' | 'approved' | 'rejected'

export const APPROVAL_STATUSES = [
  'waiting_user',
  'approved',
  'rejected',
] as const satisfies readonly ApprovalStatus[]

export type ApprovalDecision = 'approve' | 'reject'

export const APPROVAL_DECISIONS = [
  'approve',
  'reject',
] as const satisfies readonly ApprovalDecision[]

export type ConversationEventType =
  | 'message.accepted'
  | 'turn.status'
  | 'model.status'
  | 'tool.proposed'
  | 'tool.running'
  | 'tool.completed'
  | 'tool.failed'
  | 'waiting_user'
  | 'assistant.delta'
  | 'assistant.completed'
  | 'turn.failed'

export const CONVERSATION_EVENT_TYPES = [
  'message.accepted',
  'turn.status',
  'model.status',
  'tool.proposed',
  'tool.running',
  'tool.completed',
  'tool.failed',
  'waiting_user',
  'assistant.delta',
  'assistant.completed',
  'turn.failed',
] as const satisfies readonly ConversationEventType[]

/** Mirror of FastAPI Query constraints in routers/conversations.py. */
export const PAGINATION_CURSOR_QUERY_CONSTRAINTS = {
  default: null,
  min: 0,
} as const

export const CONVERSATION_LIST_QUERY_CONSTRAINTS = {
  limit: { default: 20, min: 1, max: 100 },
  cursor: PAGINATION_CURSOR_QUERY_CONSTRAINTS,
} as const

export const MESSAGE_LIST_QUERY_CONSTRAINTS = {
  limit: { default: 50, min: 1, max: 200 },
  cursor: PAGINATION_CURSOR_QUERY_CONSTRAINTS,
} as const

export const CONVERSATION_EVENT_QUERY_CONSTRAINTS = {
  since: { default: 0, min: 0 },
} as const

export type ApprovalRisk = 'low' | 'medium' | 'high'

export interface AgentToolError {
  code: string
  message: string
  resolution: string
  retryable: boolean
}

export interface AgentToolResult<T = unknown> {
  ok: boolean
  data: T | null
  task_id: string | null
  evidence_ids: string[]
  requires_approval: boolean
  next_action: string | null
  error: AgentToolError | null
}

export interface ConversationCreateRequest {
  title?: string | null
}

export interface MessageCreateRequest {
  content: string
  idempotency_key: string
  preferred_skill_id?: string | null
  bound_task_id?: string | null
}

export interface ApprovalDecisionRequest {
  decision: ApprovalDecision
  idempotency_key: string
  /** Rejection only: with a comment the agent adapts and continues; without, the turn ends. */
  comment?: string | null
}

export interface ConversationListQuery {
  limit?: number
  cursor?: number | null
}

export interface MessageListQuery {
  limit?: number
  cursor?: number | null
}

export interface ConversationEventQuery {
  since?: number
}

export interface Conversation {
  id: string
  title: string | null
  kind?: 'notebook' | 'proposal' | string
  status: ConversationStatus
  last_message_seq: number
  last_event_seq: number
  active_turn_id: string | null
  created_at: string
  updated_at: string
  archived_at: string | null
  pending_approval?: AgentApprovalPresentation | null
  pending_approvals?: AgentApprovalPresentation[]
  failure?: AgentTurnFailurePresentation | null
  /** Lens frozen for the active turn. Null when that turn was recorded before lenses. */
  active_turn_preference_snapshot?: LensSnapshot | null
}

export interface AgentToolCallPresentation {
  repro_run_id?: string | null
  tool_call_id: string
  skill_id: string
  skill_version: string
  tool_name: string
  tool_version: string
  status: ToolCallStatus
  task_id: string | null
  evidence_ids: string[]
  latency_ms: number | null
  error_code: string | null
  summary: string
  next_action: string | null
  /** Pickable candidates (find_tasks). Ids stay internal; only titles are shown. */
  choices?: AgentToolChoice[]
}

export interface AgentToolChoice {
  kind: 'task'
  task_id: string
  title: string
  status: string
  updated_at: string | null
  has_report: boolean
  /** Plain-Chinese hint telling same-named tasks apart (repos, report version, goal diff). */
  detail?: string | null
}

export interface AgentApprovalDetail {
  label: string
  value: string
  kind?: 'text' | 'quote' | 'rewrite' | string
}

export interface AgentApprovalPresentation {
  id: string
  tool_call_id: string
  status: ApprovalStatus
  reason: string
  impact: string
  required_action: string
  risk: ApprovalRisk
  action_title?: string | null
  details?: AgentApprovalDetail[]
}

export interface AgentTurnFailurePresentation {
  turn_id: string
  error_code: string
  message: string
  resolution: string
  retryable: boolean
}

export interface ConversationMessage {
  id: string
  conversation_id: string
  seq: number
  role: MessageRole
  content: string
  turn_id: string | null
  tool_call_id: string | null
  task_id: string | null
  evidence_ids: string[]
  idempotency_key: string | null
  input_fingerprint: string | null
  created_at: string
  tool_presentation?: AgentToolCallPresentation | null
  /** P1-1/P1-2: claim labels after the evidence gate + snapshot of cited sources */
  meta?: {
    claims?: { label: string; text: string; evidence_ids: string[]; downgraded?: boolean }[]
    citations?: Record<string, { source_id: string; chunk_id: string; title: string; kind?: string; page?: number }>
    research_guides?: string[]
    /** Display-only model reasoning shown for this turn (never fed back to the model). */
    reasoning?: string[]
  }
  /** Lens frozen when this message was accepted. Null means it was not recorded. */
  preference_snapshot?: LensSnapshot | null
}

export interface AgentTurn {
  id: string
  conversation_id: string
  user_message_id: string
  status: TurnStatus
  skill_id: string | null
  skill_version: string | null
  proposed_call_count: number
  model_operation_status: string | null
  continuation: Record<string, unknown>
  error_code: string | null
  created_at: string
  updated_at: string
  completed_at: string | null
}

export interface AgentToolCall {
  id: string
  conversation_id: string
  turn_id: string
  call_seq: number
  skill_id: string
  skill_version: string
  tool_name: string
  tool_version: string
  arguments: Record<string, unknown>
  input_fingerprint: string
  status: ToolCallStatus
  result_summary: Record<string, unknown>
  task_id: string | null
  evidence_ids: string[]
  latency_ms: number | null
  approval_id: string | null
  error_code: string | null
  idempotency_key: string
  created_at: string
  updated_at: string
  completed_at: string | null
}

export interface AgentApproval {
  id: string
  conversation_id: string
  turn_id: string
  tool_call_id: string
  status: ApprovalStatus
  reason: string
  impact: string
  required_action: string
  risk: ApprovalRisk
  created_at: string
  resolved_at: string | null
}

export interface ConversationEvent {
  id: string
  conversation_id: string
  seq: number
  event_type: ConversationEventType
  payload: Record<string, unknown>
  created_at: string
}

export interface ConversationPage {
  items: Conversation[]
  next_cursor: string | null
}

export interface MessagePage {
  items: ConversationMessage[]
  next_cursor: string | null
}

export interface ConversationEventPage {
  items: ConversationEvent[]
}

export interface MessageAcceptedResponse {
  conversation_id: string
  message_id: string
  turn_id: string
  status: TurnStatus
  preference_snapshot?: LensSnapshot | null
}

export interface ApprovalDecisionResponse {
  conversation_id: string
  approval_id: string
  turn_id: string
  status: ApprovalStatus
}
