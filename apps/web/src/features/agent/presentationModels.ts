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
  reproRunId?: string | null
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

const HAN = /[\u3400-\u9fff]/

/** Chinese copy for tool error codes; English service messages are never shown to users. */
const TOOL_ERROR_COPY: Record<string, { summary: string; next: string | null }> = {
  VERSION_CONFLICT: { summary: '报告已有更新的版本，这次修改没有生效。', next: '重新读取最新报告后再提一次修改。' },
  GENERATION_NEEDS_REVIEW: { summary: '上一次生成没有完成，这次没有重复生成。', next: '可以稍后重试，或换一处修改。' },
  REPORT_EVIDENCE_GATE_BLOCKED: { summary: '新写的内容证据核对没通过（没有证据支撑的句子太多），没有生成新版本，报告保持原样。', next: '先补一轮证据再改这一章，或把修改要求收窄到已有证据能支撑的内容。' },
  REPORT_BUDGET_EXHAUSTED: { summary: '这个任务已批准的报告生成预算用完了，这次修改没有执行。', next: '到任务页批准一次新的生成预算后再试，或换一个任务。' },
  MODEL_QUOTA_EXHAUSTED: { summary: '模型账户余额不足，这一步没有执行，什么都没有改动。', next: '充值后再重新发起这一步。' },
  MODEL_AUTH_FAILED: { summary: '模型服务认证失败（API Key 无效或无权限），这一步没有执行。', next: '在设置里检查模型 API Key 后再试。' },
  REPORT_BUDGET_UNAVAILABLE: { summary: '这次没读到已批准的生成预算（系统正忙），没有调用模型，报告保持原样。', next: '稍等片刻后重新发起这次修改。' },
  TASK_STATE_CONFLICT: { summary: '任务当前所处阶段不允许这个操作。', next: '先完成任务当前需要的一步。' },
  TASK_CHOICE_REQUIRED: { summary: '有多个同名任务，需要你先在候选卡里选一个。', next: null },
  REPORT_NOT_READY: { summary: '这份报告还没有准备好。', next: '等报告生成完成后再试。' },
  REPORT_SNAPSHOT_NOT_FOUND: { summary: '没有找到这份报告。', next: null },
  ARTIFACT_NOT_FOUND: { summary: '没有找到对应的研究内容。', next: null },
  INVALID_TOOL_ARGUMENTS: { summary: '参数不符合要求，Agent 会修正后重试。', next: null },
  TOOL_NOT_FOUND: { summary: '这个操作暂不可用。', next: null },
  IDEMPOTENCY_CONFLICT: { summary: '同样的请求已经提交过。', next: null },
  REGENERATION_APPROVAL_REQUIRED: { summary: '需要先批准再生成。', next: null },
  DOMAIN_ACTION_FAILED: { summary: '这个操作没有成功。', next: '稍后重试，或换一种说法。' },
  FULL_REGEN_NOT_AVAILABLE: { summary: '整份报告不能一次重写，改为按章节重新生成。', next: null },
  TOOL_NOT_ALLOWED: { summary: '这一步需要的操作在当前模式里用不了，没有做任何改动。', next: null },
  TOOL_CALL_LIMIT_REACHED: { summary: '这一轮能调用的工具次数用完了，这一步没有执行。', next: '发一条新消息让我接着做。' },
  REPEATED_TOOL_CALL: { summary: '同样的操作已经做过，不再重复。', next: null },
  USER_ASKED_TO_WAIT: { summary: '你说了先不做这一步，所以没有执行。', next: null },
  PLAN_REVIEW_REQUIRED: { summary: '新计划刚生成，需要你先看过再批准，我没有替你批准。', next: '在任务页查看新计划后批准。' },
  NOT_EXECUTED: { summary: '这一步在等待你审批时没有执行。', next: null },
  TOOL_TIMEOUT: { summary: '这一步太久没有返回，已停止等待。', next: '稍后重试。' },
}

function chineseOnly(value: string | null | undefined, fallback: string): string {
  const text = safeBusinessText(value ?? '', '')
  return text && HAN.test(text) ? text : fallback
}

export function toolCardFromPresentation(
  call: AgentToolCallPresentation,
): ToolCardModel {
  const errorCopy =
    call.status === 'failed' && call.error_code ? TOOL_ERROR_COPY[call.error_code] : undefined
  return {
    id: call.tool_call_id,
    label: getToolLabel(call.tool_name),
    status: call.status,
    // Server-side Chinese user copy (AgentToolError.user_message) wins; the table covers
    // codes whose server message is English model-facing text.
    summary: chineseOnly(
      call.summary,
      errorCopy?.summary ?? getToolStatusSummary(call.tool_name, call.status),
    ),
    nextAction: chineseOnly(call.next_action, '') || errorCopy?.next || null,
    taskId: call.task_id,
    evidenceIds: [...call.evidence_ids],
    toolName: call.tool_name,
    choices: call.choices ?? [],
    reproRunId: call.repro_run_id && /^[0-9a-f]{12}$/.test(call.repro_run_id) ? call.repro_run_id : null,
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
