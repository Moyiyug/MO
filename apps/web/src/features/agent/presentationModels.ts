import type {
  AgentApprovalDetail,
  AgentToolCall,
  AgentToolChoice,
  AgentToolCallPresentation,
  ApprovalRisk,
  ApprovalStatus,
  ConversationEvent,
  ConversationMessage,
  ToolCallStatus,
} from '@/types/agent'

import {
  getToolLabel,
  getToolPresentation,
  getToolStatusSummary,
  safeBusinessText,
} from './toolPresentation'

export interface ApprovalCardModel {
  approvalId: string
  conversationId: string
  status: ApprovalStatus
  reason: string
  impact: string
  requiredAction: string
  risk?: ApprovalRisk | null
  actionTitle?: string | null
  details?: AgentApprovalDetail[]
}

function approvalDetails(value: unknown): AgentApprovalDetail[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item) => {
    if (!item || typeof item !== 'object') return []
    const record = item as Record<string, unknown>
    const label = nonBlank(record.label)
    const text = nonBlank(record.value)
    if (!label || !text) return []
    return [{ label, value: text, kind: nonBlank(record.kind) ?? 'text' }]
  })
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
  toolName?: string
  choices?: AgentToolChoice[]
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
    actionTitle: nonBlank(event.payload.action_title),
    details: approvalDetails(event.payload.details),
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
  return {
    id: call.tool_call_id,
    label: getToolLabel(call.tool_name),
    status: call.status,
    summary: safeBusinessText(
      call.summary,
      getToolStatusSummary(call.tool_name, call.status),
    ),
    nextAction: safeBusinessText(call.next_action, '') || null,
    taskId: call.task_id,
    evidenceIds: [...call.evidence_ids],
    toolName: call.tool_name,
    choices: call.choices ?? [],
    technicalMetadata: {
      skill_id: safeBusinessText(call.skill_id, '—'),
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
