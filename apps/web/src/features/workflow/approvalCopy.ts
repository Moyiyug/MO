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

export function approvalCopyFor(code: string | null | undefined, rawReason?: string | null): ApprovalCopy {
  if (code && COPY[code]) return COPY[code]
  const raw = rawReason?.trim() ?? ''
  return { ...DEFAULT_APPROVAL_COPY, why: raw && !MACHINE_CODE.test(raw) ? raw : '' }
}
