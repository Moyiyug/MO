import type { AgentToolCall, ToolCallStatus } from '@/types/agent'

const SENSITIVE_KEY_SEGMENTS = new Set([
  'authorization',
  'auth',
  'credential',
  'key',
  'password',
  'path',
  'secret',
  'stack',
  'token',
])
const WINDOWS_ABSOLUTE_PATH = /(?:^|[^a-z0-9])(?:[a-z]:[\\/])[^\s"'`\])}]+/i
const UNC_PATH = /(?:^|[^a-z0-9\\])\\\\[^\\\s]+\\[^\s"'`\])}]+/i
// A path segment must contain a letter, so arithmetic such as `/255` or `/2` is not mistaken for a path.
const UNIX_ABSOLUTE_PATH = /(?:^|[\s"'`([{:=>])\/(?!\/)(?=[^\s"'`\])}]*[a-z_])[^\s"'`\])}]+/i
const BEARER_CREDENTIAL = /\bbearer\s+([^\s,;]+)/gi
const CREDENTIAL_ASSIGNMENT = /(?:^|[^a-z0-9])((?:credential|password|api[_ -]?key|token|secret|auth(?:orization)?|base[_ -]?url))\s*[:=]\s*([^\n,;]+)/gi
const PROVIDER_KEY = /\bsk-(?:proj-)?[a-z0-9_-]{8,}\b/i
const GITHUB_TOKEN = /\b(?:ghp_[a-z0-9]{20,}|github_pat_[a-z0-9_]{20,})\b/i
const SLACK_TOKEN = /\bxox[aboprs]-[a-z0-9-]{10,}\b/i
const AWS_ACCESS_KEY = /\bAKIA[0-9A-Z]{16}\b/
const JWT_TOKEN = /\beyJ[a-z0-9_-]*\.[a-z0-9_-]+\.[a-z0-9_-]+\b/i
const URL_USERINFO = /https?:\/\/[^/\s@]+@[^\s"'`]+/i
const SAFE_CREDENTIAL_SENTINEL = /^(?:missing|unavailable|not\s+configured|redacted|none|null|absent)$/i
const STACK_TRACE = /traceback\s*\(most recent call last\)|\bat\s+[^\n]+\([^\n]+:\d+:\d+\)/i
const MAX_METADATA_DEPTH = 5
const MAX_METADATA_ITEMS = 24
const MAX_METADATA_STRING = 240

const TOOL_LABELS: Record<string, string> = {
  'repro.prepare': '准备仓库复现',
  'repro.list_runs': '查找本开题的复现',
  'repro.inspect': '查看复现进度与结果',
  'repro.start': '开始已批准的复现',
  'repro.recover': '准备复现恢复计划',
  'task_manage.create_task': '创建研究任务',
  'task_manage.get_task': '读取研究任务',
  'task_manage.list_tasks': '查找研究任务',
  'plan_manage.get_plan': '读取调研计划',
  'plan_manage.submit_clarifications': '补充计划信息',
  'plan_manage.approve_plan': '批准调研计划',
  'plan_manage.request_replan': '重新制定调研计划',
  'execution_manage.start_execution': '推进调研执行',
  'execution_manage.get_execution_status': '读取执行进度',
  'research_read.list_evidence': '读取研究证据',
  'research_read.scout_papers': '补充论文证据',
  'research_read.get_artifacts': '读取科研产物',
  'research_read.get_artifact_version': '读取科研产物版本',
  'research_read.compare_artifact_versions': '对比科研产物版本',
  'report_manage.get_report': '读取研究报告',
  'report_manage.get_quality': '检查报告质量',
  'agent.switch_skill': '切换处理方式',
  'report_manage.confirm_report': '确认研究报告',
  'report_manage.rewrite_sentence': '改写报告单句',
  'report_manage.request_regeneration': '更新研究报告',
  'task_manage.create': '创建研究任务',
  'task_manage.get': '读取研究任务',
  'task_manage.list': '查找研究任务',
  'plan_manage.generate': '制定调研计划',
  'plan_manage.get': '读取调研计划',
  'plan_manage.clarify': '补充计划信息',
  'plan_manage.approve': '批准调研计划',
  'execution_manage.start': '推进调研执行',
  'execution_manage.status': '读取执行进度',
  'execution_manage.resolve_step_approval': '处理执行审批',
  'research_read.evidence': '读取研究证据',
  'research_read.artifacts': '读取科研产物',
  'research_read.comparison': '读取研究对比',
  'report_manage.generate': '生成研究报告',
  'report_manage.get': '读取研究报告',
  'report_manage.quality': '检查报告质量',
  'report_manage.confirm': '确认研究报告',
  'report_manage.regenerate': '更新研究报告',
  'proposal.get_state': '读取开题进度',
  'proposal.record_intake': '记录研究动机',
  'proposal.ask_frontier': '提出澄清问题',
  'proposal.record_answers': '记录你的回答',
  'proposal.scan_landscape': '扫描领域文献',
  'proposal.add_landscape_items': '整理方法族全景',
  'proposal.flag_background_gap': '标记背景缺口',
  'proposal.build_knowledge_map': '生成知识地图',
  'proposal.teach_concept': '讲解基础概念',
  'proposal.give_analogy': '打个比方',
  'proposal.propose_guided_learning': '提议进入引导学习',
  'proposal.propose_directions': '列出候选方向',
  'proposal.critique_direction': '质询研究方向',
  'proposal.choose_direction': '记录选定方向',
  'proposal.draft_contract': '起草研究契约',
  'proposal.propose_tasks': '拆分研究任务',
  'proposal.advance': '进入下一阶段',
  'proposal.go_back': '回到上一阶段',
}

const GROUP_FALLBACKS: Record<string, { label: string; summary: string }> = {
  proposal: {
    label: '推进开题',
    summary: 'Agent 正在更新开题进度。',
  },
  task_manage: {
    label: '管理研究任务',
    summary: 'Agent 正在通过受控任务能力处理请求。',
  },
  plan_manage: {
    label: '管理调研计划',
    summary: 'Agent 正在通过受控计划能力处理请求。',
  },
  execution_manage: {
    label: '管理调研执行',
    summary: 'Agent 正在通过受控执行能力处理请求。',
  },
  research_read: {
    label: '读取研究资料',
    summary: 'Agent 正在读取已有研究资产。',
  },
  report_manage: {
    label: '管理研究报告',
    summary: 'Agent 正在通过受控报告能力处理请求。',
  },
}

export const TOOL_STATUS_LABEL: Record<ToolCallStatus, string> = {
  proposed: '准备中',
  waiting_user: '等待你确认',
  running: '处理中',
  completed: '已完成',
  failed: '未完成',
  rejected: '已拒绝',
}

export type SanitizedToolMetadata =
  | string
  | number
  | boolean
  | null
  | SanitizedToolMetadata[]
  | { [key: string]: SanitizedToolMetadata }

function sanitizeValue(value: unknown, depth: number): SanitizedToolMetadata {
  if (value === null || typeof value === 'boolean' || typeof value === 'number') {
    return value
  }
  if (typeof value === 'string') {
    return safeBusinessText(value, '[已隐藏]')
  }
  if (depth >= MAX_METADATA_DEPTH) return '[已折叠]'
  if (Array.isArray(value)) {
    return value
      .slice(0, MAX_METADATA_ITEMS)
      .map((item) => sanitizeValue(item, depth + 1))
  }
  if (typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .filter(([key]) => !isSensitiveMetadataKey(key))
        .slice(0, MAX_METADATA_ITEMS)
        .map(([key, item]) => [key, sanitizeValue(item, depth + 1)]),
    )
  }
  return String(value).slice(0, MAX_METADATA_STRING)
}

export function isSensitiveMetadataKey(key: string): boolean {
  const normalized = key
    .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1_$2')
    .toLowerCase()
  const segments = normalized.split(/[^a-z0-9]+/).filter(Boolean)
  if (segments.some((segment) => SENSITIVE_KEY_SEGMENTS.has(segment))) {
    return true
  }
  return segments.some(
    (segment, index) =>
      segment === 'base' && segments[index + 1] === 'url',
  )
}

export function isSensitiveDisplayText(value: string): boolean {
  const hasBearerCredential = Array.from(value.matchAll(BEARER_CREDENTIAL)).some(
    ([, credential]) =>
      !isSafeCredentialSentinel(normalizeCredentialValue(credential)),
  )
  const hasCredentialAssignment = Array.from(
    value.matchAll(CREDENTIAL_ASSIGNMENT),
  ).some(([, key, rawAssignedValue]) => {
    let assignedValue = normalizeCredentialValue(rawAssignedValue)
    if (/^auth(?:orization)?$/i.test(key)) {
      assignedValue = assignedValue.replace(/^bearer\s+/i, '')
    }
    return !isSafeCredentialSentinel(assignedValue)
  })

  return (
    WINDOWS_ABSOLUTE_PATH.test(value) ||
    UNC_PATH.test(value) ||
    UNIX_ABSOLUTE_PATH.test(value) ||
    hasBearerCredential ||
    hasCredentialAssignment ||
    PROVIDER_KEY.test(value) ||
    GITHUB_TOKEN.test(value) ||
    SLACK_TOKEN.test(value) ||
    AWS_ACCESS_KEY.test(value) ||
    JWT_TOKEN.test(value) ||
    URL_USERINFO.test(value) ||
    STACK_TRACE.test(value)
  )
}

function isSafeCredentialSentinel(value: string): boolean {
  return SAFE_CREDENTIAL_SENTINEL.test(value.trim())
}

function normalizeCredentialValue(value: string): string {
  return value.trim().replace(/^["']+|["'.!?)]+$/g, '')
}

export function sanitizeToolMetadata(
  value: Record<string, unknown>,
): Record<string, SanitizedToolMetadata> {
  return sanitizeValue(value, 0) as Record<string, SanitizedToolMetadata>
}

function safeResultString(
  summary: Record<string, unknown>,
  key: string,
): string | null {
  const value = summary[key]
  if (typeof value !== 'string' || !value.trim()) return null
  const safe = safeBusinessText(value, '')
  return safe || null
}

export function safeBusinessText(value: unknown, fallback: string): string {
  if (typeof value !== 'string') return fallback
  const normalized = value.trim()
  if (!normalized || isSensitiveDisplayText(normalized)) return fallback
  return normalized.slice(0, MAX_METADATA_STRING)
}

export function safeAgentMarkdown(value: unknown, fallback: string): string {
  if (typeof value !== 'string') return fallback
  if (!value.trim() || isSensitiveDisplayText(value)) return fallback
  return value.slice(0, 50_000)
}

const REDACTED_LINE = '〔此处包含无法安全展示的技术信息，已隐藏〕'

/**
 * Line-level variant of safeAgentMarkdown for long notebook answers: hides only the lines that
 * look like secrets, local paths or stack traces instead of discarding the whole answer.
 */
export function redactAgentMarkdown(value: unknown, fallback: string): string {
  if (typeof value !== 'string') return fallback
  // Leading indentation and trailing whitespace can be part of a code block.
  const markdown = value.slice(0, 50_000)
  if (!markdown.trim()) return fallback
  if (!isSensitiveDisplayText(markdown)) return markdown
  let kept = 0
  const lines = markdown.split('\n').map((line) => {
    if (!line.trim()) return line
    if (isSensitiveDisplayText(line)) return REDACTED_LINE
    kept += 1
    return line
  })
  return kept === 0 ? fallback : lines.join('\n')
}

export interface ToolPresentation {
  label: string
  statusLabel: string
  summary: string
  nextAction: string | null
  technicalMetadata: Record<string, string | number | null>
}

export function getToolLabel(toolName: string): string {
  const group = toolName.split('.', 1)[0]
  return TOOL_LABELS[toolName] ?? GROUP_FALLBACKS[group]?.label ?? '处理研究请求'
}

export function getToolStatusSummary(
  toolName: string,
  status: ToolCallStatus,
): string {
  if (status === 'completed') return '这项受控研究能力已完成。'
  if (status === 'failed') return '这项受控研究能力未能完成。'
  if (status === 'rejected') return '这项受控研究能力已被拒绝。'
  const group = toolName.split('.', 1)[0]
  return (
    GROUP_FALLBACKS[group]?.summary ??
    'Agent 正在调用一项受控研究能力。'
  )
}

export function getToolPresentation(call: AgentToolCall): ToolPresentation {
  const resultSummary = safeResultString(call.result_summary, 'summary')

  return {
    label: getToolLabel(call.tool_name),
    statusLabel: TOOL_STATUS_LABEL[call.status],
    summary: resultSummary ?? getToolStatusSummary(call.tool_name, call.status),
    nextAction: safeResultString(call.result_summary, 'next_action'),
    technicalMetadata: {
      call_seq: call.call_seq,
      skill_version: safeBusinessText(call.skill_version, '—'),
      tool_version: safeBusinessText(call.tool_version, '—'),
      latency_ms: call.latency_ms,
    },
  }
}
