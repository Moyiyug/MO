import type {
  AgentToolCall,
  AgentToolCallPresentation,
  ApprovalRisk,
  ApprovalStatus,
  ConversationEvent,
  ConversationMessage,
  ToolCallStatus,
} from '@/types/agent'

import { getToolPresentation, safeBusinessText } from './toolPresentation'

export interface ApprovalCardModel {
  approvalId: string
  conversationId: string
  status: ApprovalStatus
  reason: string
  impact: string
  requiredAction: string
  risk?: ApprovalRisk | null
}

export type ToolCardStatus = ToolCallStatus | 'recorded'

export interface ToolCardModel {
  id: string
  label: string
  status: ToolCardStatus
  summary: string
  nextAction: string | null
  taskId: string | null
  evidenceIds: string[]
  technicalMetadata: Record<string, string | number | null>
}

function nonBlank(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

export function approvalCardFromWaitingEvent(
  event: ConversationEvent,
): ApprovalCardModel | null {
  if (event.event_type !== 'waiting_user') return null
  const approvalId = nonBlank(event.payload.approval_id)
  if (!approvalId) return null

  return {
    approvalId,
    conversationId: event.conversation_id,
    status: 'waiting_user',
    reason: nonBlank(event.payload.reason) ?? '该操作需要显式确认。',
    impact: nonBlank(event.payload.impact) ?? '批准后可能推进受控研究操作。',
    requiredAction:
      nonBlank(event.payload.required_action) ?? '请选择批准或拒绝。',
    risk: null,
  }
}

export function toolCardFromMessage(
  message: ConversationMessage,
): ToolCardModel | null {
  if (message.role !== 'tool') return null
  return {
    id: message.tool_call_id ?? message.id,
    label: '研究能力记录',
    status: 'recorded',
    summary: 'Agent 已记录一项受控研究能力的返回结果。',
    nextAction: null,
    taskId: message.task_id,
    evidenceIds: [...message.evidence_ids],
    technicalMetadata: {},
  }
}

export function toolCardFromPresentation(
  call: AgentToolCallPresentation,
): ToolCardModel {
  const presentation = getToolPresentation({
    ...call,
    id: call.tool_call_id,
    conversation_id: '',
    turn_id: '',
    call_seq: 0,
    arguments: {},
    input_fingerprint: '',
    result_summary: {},
    approval_id: null,
    idempotency_key: '',
    created_at: '',
    updated_at: '',
    completed_at: null,
  })
  return {
    id: call.tool_call_id,
    label: presentation.label,
    status: call.status,
    summary: presentation.summary,
    nextAction: null,
    taskId: call.task_id,
    evidenceIds: [...call.evidence_ids],
    technicalMetadata: {
      skill_version: safeBusinessText(call.skill_version, '—'),
      tool_version: safeBusinessText(call.tool_version, '—'),
      latency_ms: call.latency_ms,
    },
  }
}

export function toolCardFromAgentToolCall(
  call: AgentToolCall,
): ToolCardModel {
  const presentation = getToolPresentation(call)
  return {
    id: call.id,
    label: presentation.label,
    status: call.status,
    summary: presentation.summary,
    nextAction: presentation.nextAction,
    taskId: call.task_id,
    evidenceIds: [...call.evidence_ids],
    technicalMetadata: { ...presentation.technicalMetadata },
  }
}
