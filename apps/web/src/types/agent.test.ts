import { describe, expect, expectTypeOf, it } from 'vitest'

import {
  APPROVAL_DECISIONS,
  APPROVAL_STATUSES,
  CONVERSATION_EVENT_TYPES,
  CONVERSATION_EVENT_QUERY_CONSTRAINTS,
  CONVERSATION_LIST_QUERY_CONSTRAINTS,
  CONVERSATION_STATUSES,
  MESSAGE_ROLES,
  MESSAGE_LIST_QUERY_CONSTRAINTS,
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
  ConversationEventQuery,
  ConversationEventPage,
  ConversationListQuery,
  ConversationMessage,
  ConversationPage,
  MessageAcceptedResponse,
  MessageCreateRequest,
  MessageListQuery,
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

const conversationListQuery = {
  limit: 20,
  cursor: null,
} satisfies ConversationListQuery

const conversationListQueryWithDefaults = {} satisfies ConversationListQuery

const messageListQuery = {
  limit: 50,
  cursor: 0,
} satisfies MessageListQuery

const messageListQueryWithDefaults = {} satisfies MessageListQuery

const conversationEventQuery = {
  since: 0,
} satisfies ConversationEventQuery

const conversationEventQueryWithDefaults = {} satisfies ConversationEventQuery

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

  it('keeps conversations router query defaults and bounds', () => {
    expect(CONVERSATION_LIST_QUERY_CONSTRAINTS).toEqual({
      limit: { default: 20, min: 1, max: 100 },
      cursor: { default: null, min: 0 },
    })
    expect(MESSAGE_LIST_QUERY_CONSTRAINTS).toEqual({
      limit: { default: 50, min: 1, max: 200 },
      cursor: { default: null, min: 0 },
    })
    expect(CONVERSATION_EVENT_QUERY_CONSTRAINTS).toEqual({
      since: { default: 0, min: 0 },
    })
  })

  it('keeps compile-time fixtures for public M15 Agent schemas', () => {
    expectTypeOf(conversation).toMatchTypeOf<Conversation>()
    expectTypeOf(message).toMatchTypeOf<ConversationMessage>()
    expectTypeOf(turn).toMatchTypeOf<AgentTurn>()
    expectTypeOf(toolCall).toMatchTypeOf<AgentToolCall>()
    expectTypeOf(approval).toMatchTypeOf<AgentApproval>()
    expectTypeOf(event).toMatchTypeOf<ConversationEvent>()
    expectTypeOf(toolResult).toMatchTypeOf<AgentToolResult<Record<string, unknown>>>()
    expectTypeOf(conversationPage).toMatchTypeOf<ConversationPage>()
    expectTypeOf(messagePage).toMatchTypeOf<MessagePage>()
    expectTypeOf(eventPage).toMatchTypeOf<ConversationEventPage>()
    expectTypeOf(createRequest).toMatchTypeOf<ConversationCreateRequest>()
    expectTypeOf(createRequestWithDefaultTitle).toMatchTypeOf<ConversationCreateRequest>()
    expectTypeOf(messageRequest).toMatchTypeOf<MessageCreateRequest>()
    expectTypeOf(approvalRequest).toMatchTypeOf<ApprovalDecisionRequest>()
    expectTypeOf(messageAccepted).toMatchTypeOf<MessageAcceptedResponse>()
    expectTypeOf(approvalResponse).toMatchTypeOf<ApprovalDecisionResponse>()
    expectTypeOf(conversationListQuery).toMatchTypeOf<ConversationListQuery>()
    expectTypeOf(conversationListQueryWithDefaults).toMatchTypeOf<ConversationListQuery>()
    expectTypeOf(messageListQuery).toMatchTypeOf<MessageListQuery>()
    expectTypeOf(messageListQueryWithDefaults).toMatchTypeOf<MessageListQuery>()
    expectTypeOf(conversationEventQuery).toMatchTypeOf<ConversationEventQuery>()
    expectTypeOf(conversationEventQueryWithDefaults).toMatchTypeOf<ConversationEventQuery>()
  })

  it('keeps required and nullable message and mutation boundaries', () => {
    const nullableMessage = {
      ...message,
      turn_id: null,
      tool_call_id: null,
      task_id: null,
      idempotency_key: null,
      input_fingerprint: null,
    } satisfies ConversationMessage
    expectTypeOf(nullableMessage.turn_id).toMatchTypeOf<string | null>()

    // @ts-expect-error ConversationMessage response fields are required.
    const incompleteMessage: ConversationMessage = {}
    // @ts-expect-error Message mutation idempotency_key is required.
    const messageWithoutIdempotencyKey: MessageCreateRequest = {
      content: 'Compare the evidence.',
    }
    // @ts-expect-error Approval mutation idempotency_key is required.
    const approvalWithoutIdempotencyKey: ApprovalDecisionRequest = {
      decision: 'approve',
    }

    expectTypeOf(incompleteMessage).toMatchTypeOf<ConversationMessage>()
    expectTypeOf(messageWithoutIdempotencyKey).toMatchTypeOf<MessageCreateRequest>()
    expectTypeOf(approvalWithoutIdempotencyKey).toMatchTypeOf<ApprovalDecisionRequest>()
  })
})
