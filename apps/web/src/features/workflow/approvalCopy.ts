export interface ApprovalCopy {
  title: string
  why: string
  approveLabel: string
  rejectLabel: string
}

const COPY: Record<string, ApprovalCopy> = {
  INDEX_EXPANSION_APPROVAL_REQUIRED: {
    title: '这个仓库比较大，需要你确认',
    why: '为它建立检索索引预计会超过单个仓库的时间预算。继续会多花几分钟；拒绝则只用已读取的部分内容，报告里会注明。',
    approveLabel: '继续建立索引',
    rejectLabel: '跳过建索引',
  },
}

export const DEFAULT_APPROVAL_COPY: ApprovalCopy = {
  title: '这一步需要你确认',
  why: '',
  approveLabel: '批准并继续',
  rejectLabel: '拒绝',
}

const MACHINE_CODE = /^[A-Z0-9_]+$/
const ACTION_CODE = /^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$/i
const GENERIC_APPROVAL_REASONS = new Set([
  '需要批准本次验证步骤',
  '执行测试命令需要单独许可',
  '这一步需要你确认',
])

export function readableNextAction(value: string | null): string | null {
  const text = value?.trim()
  if (!text) return null
  if (text === 'approve_step') return '请审阅上方的授权对象，再决定是否继续。'
  return MACHINE_CODE.test(text) || ACTION_CODE.test(text) ? null : text
}

export function approvalExplanations(values: Array<string | null | undefined>): string[] {
  return [...new Set(values.map((value) => value?.trim()).filter((value): value is string =>
    typeof value === 'string' && value.length > 0 && !MACHINE_CODE.test(value) && !ACTION_CODE.test(value) && !GENERIC_APPROVAL_REASONS.has(value),
  ))]
}

export function approvalCopyFor(code: string | null | undefined, rawReason?: string | null): ApprovalCopy {
  if (code && COPY[code]) return COPY[code]
  const raw = rawReason?.trim() ?? ''
  return { ...DEFAULT_APPROVAL_COPY, why: raw && !MACHINE_CODE.test(raw) ? raw : '' }
}
