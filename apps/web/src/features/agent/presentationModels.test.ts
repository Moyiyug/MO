import { describe, expect, it } from 'vitest'

import type {
  AgentToolCall,
  ConversationEvent,
  ConversationMessage,
} from '@/types/agent'

import {
  approvalCardFromWaitingEvent,
  toolCardFromAgentToolCall,
  toolCardFromMessage,
  toolCardFromPresentation,
} from './presentationModels'

function waitingEvent(
  payload: Record<string, unknown>,
): ConversationEvent {
  return {
    id: 'event-1',
    conversation_id: 'conversation-1',
    seq: 7,
    event_type: 'waiting_user',
    payload,
    created_at: '2026-07-13T00:00:00Z',
  }
}

function toolMessage(): ConversationMessage {
  return {
    id: 'message-1',
    conversation_id: 'conversation-1',
    seq: 4,
    role: 'tool',
    content: JSON.stringify({
      ok: true,
      token: 'must-not-parse',
      summary: 'must-not-trust',
    }),
    turn_id: 'turn-1',
    tool_call_id: 'call-1',
    task_id: 'task-1',
    evidence_ids: ['evidence-1'],
    idempotency_key: null,
    input_fingerprint: null,
    created_at: '2026-07-13T00:00:00Z',
  }
}

function fullCall(): AgentToolCall {
  return {
    id: 'call-1',
    conversation_id: 'conversation-1',
    turn_id: 'turn-1',
    call_seq: 1,
    skill_id: 'evidence-qa',
    skill_version: '1',
    tool_name: 'research_read.list_evidence',
    tool_version: '1',
    arguments: { token: 'never-render' },
    input_fingerprint: 'fingerprint',
    status: 'completed',
    result_summary: { summary: '已读取证据', next_action: '审阅证据' },
    task_id: 'task-1',
    evidence_ids: ['evidence-1'],
    latency_ms: 12,
    approval_id: null,
    error_code: null,
    idempotency_key: 'call-key',
    created_at: '2026-07-13T00:00:00Z',
    updated_at: '2026-07-13T00:00:01Z',
    completed_at: '2026-07-13T00:00:01Z',
  }
}

describe('Agent presentation models', () => {
  it('constructs an approval model from the real waiting_user SSE payload without inventing risk', () => {
    const model = approvalCardFromWaitingEvent(
      waitingEvent({
        approval_id: 'approval-1',
        reason: 'The proposed Agent action requires user approval',
        impact: 'Create a fixed research task',
        required_action: 'Approve or reject this tool call',
      }),
    )

    expect(model).toEqual({
      approvalId: 'approval-1',
      conversationId: 'conversation-1',
      status: 'waiting_user',
      reason: 'The proposed Agent action requires user approval',
      impact: 'Create a fixed research task',
      requiredAction: 'Approve or reject this tool call',
      risk: null,
      actionTitle: null,
      details: [],
    })
  })

  it('rejects malformed or non-waiting approval events', () => {
    expect(
      approvalCardFromWaitingEvent(waitingEvent({ reason: 'missing id' })),
    ).toBeNull()
    expect(
      approvalCardFromWaitingEvent({
        ...waitingEvent({ approval_id: 'approval-1' }),
        event_type: 'turn.status',
      }),
    ).toBeNull()
  })

  it('constructs a generic recorded tool card from a message without parsing content or claiming success', () => {
    const model = toolCardFromMessage(toolMessage())

    expect(model).toEqual({
      id: 'call-1',
      label: '研究能力记录',
      status: 'recorded',
      summary: 'Agent 已记录一项受控研究能力的返回结果。',
      nextAction: null,
      taskId: 'task-1',
      evidenceIds: ['evidence-1'],
      technicalMetadata: {},
    })
    expect(JSON.stringify(model)).not.toContain('must-not-parse')
    expect(JSON.stringify(model)).not.toContain('must-not-trust')
  })

  it('returns null for non-tool messages and adapts a complete server tool call safely', () => {
    expect(toolCardFromMessage({ ...toolMessage(), role: 'assistant' })).toBeNull()

    expect(toolCardFromAgentToolCall(fullCall())).toMatchObject({
      id: 'call-1',
      label: '读取研究证据',
      status: 'completed',
      summary: '已读取证据',
      nextAction: '审阅证据',
      taskId: 'task-1',
      evidenceIds: ['evidence-1'],
    })
  })

  it('uses the typed persisted projection without parsing raw JSON or reverting completed tools to processing copy', () => {
    const model = toolCardFromPresentation({
      tool_call_id: 'call-2',
      skill_id: 'evidence-qa',
      skill_version: '1',
      tool_name: 'research_read.list_evidence',
      tool_version: '1',
      status: 'completed',
      summary: '已读取 3 条可追溯证据。',
      next_action: '审阅证据并决定是否生成报告。',
      task_id: 'task-1',
      evidence_ids: ['evidence-1'],
      latency_ms: 12,
      error_code: null,
    })

    expect(model).toMatchObject({
      label: '读取研究证据',
      status: 'completed',
      summary: '已读取 3 条可追溯证据。',
      nextAction: '审阅证据并决定是否生成报告。',
      technicalMetadata: {
        skill_id: 'evidence-qa',
        skill_version: '1',
      },
    })
    expect(model.summary).not.toContain('正在')
  })
})
