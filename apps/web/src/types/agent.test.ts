import { describe, expect, it } from 'vitest'

import {
  APPROVAL_DECISIONS,
  APPROVAL_STATUSES,
  CONVERSATION_EVENT_TYPES,
  CONVERSATION_STATUSES,
  MESSAGE_ROLES,
  TOOL_CALL_STATUSES,
  TURN_STATUSES,
} from './index'
import type {
  AgentApproval,
  AgentToolCall,
  AgentToolError,
  AgentToolResult,
  AgentTurn,
  ApprovalDecisionRequest,
  ApprovalDecisionResponse,
  Conversation,
  ConversationCreateRequest,
  ConversationEvent,
  ConversationEventPage,
  ConversationMessage,
  ConversationPage,
  MessageAcceptedResponse,
  MessageCreateRequest,
  MessagePage,
} from './index'

const conversation = {
  id: 'conversation-1',
  title: null,
  status: 'waiting_user',
  last_message_seq: 4,
  last_event_seq: 8,
  active_turn_id: 'turn-1',
  created_at: '2026-07-13T08:00:00Z',
  updated_at: '2026-07-13T08:01:00Z',
  archived_at: null,
} satisfies Conversation

const message = {
  id: 'message-1',
  conversation_id: 'conversation-1',
  seq: 1,
  role: 'user',
  content: 'Compare the evidence.',
  turn_id: 'turn-1',
  tool_call_id: null,
  task_id: 'task-1',
  evidence_ids: ['evidence-1'],
  idempotency_key: 'message-key-1',
  input_fingerprint: 'message-fingerprint-1',
  created_at: '2026-07-13T08:00:00Z',
} satisfies ConversationMessage

const turn = {
  id: 'turn-1',
  conversation_id: 'conversation-1',
  user_message_id: 'message-1',
  status: 'running',
  skill_id: 'evidence-qa',
  skill_version: '1',
  proposed_call_count: 1,
  model_operation_status: 'completed',
  continuation: { next_call_seq: 2 },
  error_code: null,
  created_at: '2026-07-13T08:00:00Z',
  updated_at: '2026-07-13T08:01:00Z',
  completed_at: null,
} satisfies AgentTurn

const toolCall = {
  id: 'tool-call-1',
  conversation_id: 'conversation-1',
  turn_id: 'turn-1',
  call_seq: 1,
  skill_id: 'evidence-qa',
  skill_version: '1',
  tool_name: 'research_read.evidence',
  tool_version: '1',
  arguments: { task_id: 'task-1' },
  input_fingerprint: 'tool-fingerprint-1',
  status: 'waiting_user',
  result_summary: {},
  task_id: 'task-1',
  evidence_ids: ['evidence-1'],
  latency_ms: null,
  approval_id: 'approval-1',
  error_code: null,
  idempotency_key: 'tool-key-1',
  created_at: '2026-07-13T08:00:00Z',
  updated_at: '2026-07-13T08:01:00Z',
  completed_at: null,
} satisfies AgentToolCall

const approval = {
  id: 'approval-1',
  conversation_id: 'conversation-1',
  turn_id: 'turn-1',
  tool_call_id: 'tool-call-1',
  status: 'waiting_user',
  reason: 'A mutating action requires confirmation.',
  impact: 'The linked task may advance.',
  required_action: 'Approve or reject the action.',
  risk: 'high',
  created_at: '2026-07-13T08:01:00Z',
  resolved_at: null,
} satisfies AgentApproval

const event = {
  id: 'event-1',
  conversation_id: 'conversation-1',
  seq: 1,
  event_type: 'message.accepted',
  payload: { message_id: 'message-1' },
  created_at: '2026-07-13T08:00:00Z',
} satisfies ConversationEvent

const toolError = {
  code: 'APPROVAL_REQUIRED',
  message: 'Approval is required.',
  resolution: 'Approve or reject the pending action.',
  retryable: false,
} satisfies AgentToolError

const toolResult = {
  ok: false,
  data: null,
  task_id: 'task-1',
  evidence_ids: ['evidence-1'],
  requires_approval: true,
  next_action: 'Review the pending approval.',
  error: toolError,
} satisfies AgentToolResult<Record<string, unknown>>

const conversationPage = {
  items: [conversation],
  next_cursor: null,
} satisfies ConversationPage

const messagePage = {
  items: [message],
  next_cursor: null,
} satisfies MessagePage

const eventPage = {
  items: [event],
} satisfies ConversationEventPage

const createRequest = {
  title: null,
} satisfies ConversationCreateRequest

const createRequestWithDefaultTitle = {} satisfies ConversationCreateRequest

const messageRequest = {
  content: 'Compare the evidence.',
  idempotency_key: 'message-key-1',
} satisfies MessageCreateRequest

const approvalRequest = {
  decision: 'approve',
  idempotency_key: 'approval-key-1',
} satisfies ApprovalDecisionRequest

const messageAccepted = {
  conversation_id: 'conversation-1',
  message_id: 'message-1',
  turn_id: 'turn-1',
  status: 'accepted',
} satisfies MessageAcceptedResponse

const approvalResponse = {
  conversation_id: 'conversation-1',
  approval_id: 'approval-1',
  turn_id: 'turn-1',
  status: 'approved',
} satisfies ApprovalDecisionResponse

describe('M15 Agent contract mirrors', () => {
  it('keeps backend enum values in declaration order', () => {
    expect(CONVERSATION_STATUSES).toEqual([
      'idle',
      'responding',
      'waiting_user',
      'failed',
      'archived',
    ])
    expect(MESSAGE_ROLES).toEqual(['user', 'assistant', 'tool', 'system'])
    expect(TURN_STATUSES).toEqual([
      'accepted',
      'running',
      'waiting_user',
      'completed',
      'failed',
    ])
    expect(TOOL_CALL_STATUSES).toEqual([
      'proposed',
      'waiting_user',
      'running',
      'completed',
      'failed',
      'rejected',
    ])
    expect(APPROVAL_STATUSES).toEqual([
      'waiting_user',
      'approved',
      'rejected',
    ])
    expect(APPROVAL_DECISIONS).toEqual(['approve', 'reject'])
    expect(CONVERSATION_EVENT_TYPES).toEqual([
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
    ])
  })

  it('accepts fixtures matching every public M15 Agent schema', () => {
    expect({
      conversation,
      message,
      turn,
      toolCall,
      approval,
      event,
      toolResult,
      conversationPage,
      messagePage,
      eventPage,
      createRequest,
      createRequestWithDefaultTitle,
      messageRequest,
      approvalRequest,
      messageAccepted,
      approvalResponse,
    }).toBeDefined()
  })
})
