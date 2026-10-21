import { Button } from '@/components/ui/button'
import type { ReportSnapshotStatus } from '@/types'

interface ReportConfirmBarProps {
  snapshotVersion: number
  blocked: boolean
  qualityMatches: boolean
  status: ReportSnapshotStatus
  pending: boolean
  onConfirm: () => void
  onExport?: () => void
  exportPending?: boolean
  onRecheck?: () => void
  recheckPending?: boolean
}

export function ReportConfirmBar({
  snapshotVersion, blocked, qualityMatches, status, pending, onConfirm,
  onExport, exportPending = false, onRecheck, recheckPending = false,
}: ReportConfirmBarProps) {
  const snapshotBlocked = status === 'blocked'
  const disabled = blocked || snapshotBlocked || !qualityMatches || status === 'confirmed' || pending
  const reason = blocked || snapshotBlocked
    ? '存在关键质量问题，不能确认。'
    : !qualityMatches
      ? '所选版本没有匹配的质量评估，不能确认。'
      : status === 'confirmed'
        ? '该版本已确认。'
        : '确认后任务进入完成状态。'
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-m3-surface-container-low px-4 py-3">
      <p className={disabled && status !== 'confirmed' ? 'text-sm text-m3-on-error-container' : 'text-sm text-[var(--mo-ink-muted)]'}>{reason}</p>
      <div className="flex flex-wrap items-center gap-2">
        {(blocked || snapshotBlocked) && status !== 'confirmed' && onRecheck && (
          <Button type="button" variant="outline" disabled={recheckPending} onClick={onRecheck}>
            {recheckPending ? '复检中…' : '按最新规则复检'}
          </Button>
        )}
        {onExport && (
          <Button type="button" variant="outline" disabled={exportPending} onClick={onExport} aria-label="导出 Markdown">
            {exportPending ? '导出中…' : '导出 Markdown'}
          </Button>
        )}
        <Button type="button" disabled={disabled} onClick={onConfirm} aria-label={`确认报告版本 ${snapshotVersion}`}>确认版本 {snapshotVersion}</Button>
      </div>
    </div>
  )
}
