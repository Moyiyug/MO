import { Button } from '@/components/ui/button'
import type { ReportSnapshotStatus } from '@/types'

interface ReportConfirmBarProps {
  snapshotVersion: number
  blocked: boolean
  qualityMatches: boolean
  status: ReportSnapshotStatus
  pending: boolean
  onConfirm: () => void
}

export function ReportConfirmBar({ snapshotVersion, blocked, qualityMatches, status, pending, onConfirm }: ReportConfirmBarProps) {
  const snapshotBlocked = status === 'blocked'
  const disabled = blocked || snapshotBlocked || !qualityMatches || status === 'confirmed' || pending
  const reason = blocked || snapshotBlocked
    ? '存在关键质量问题，不能确认。'
    : !qualityMatches
      ? '所选版本没有匹配的质量评估，不能确认。'
      : status === 'confirmed'
        ? '该版本已确认。'
        : '确认后任务进入完成状态。'
  return <div className="flex flex-wrap items-center justify-between gap-3 border-y border-[var(--mo-line)] py-4"><p className={disabled && status !== 'confirmed' ? 'text-sm text-red-800' : 'text-sm text-[var(--mo-ink-muted)]'}>{reason}</p><Button type="button" disabled={disabled} onClick={onConfirm} aria-label={`确认报告版本 ${snapshotVersion}`}>确认版本 {snapshotVersion}</Button></div>
}
