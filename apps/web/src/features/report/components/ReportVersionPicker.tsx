import type { ReportSnapshotSummary } from '@/types'
import { REPORT_SNAPSHOT_STATUS_COPY } from '@/lib/uiCopy'

export function ReportVersionPicker({ versions, selectedVersion, onChange }: {
  versions: ReportSnapshotSummary[]
  selectedVersion: number
  onChange: (version: number) => void
}) {
  return <label className="flex items-center gap-2 text-sm"><span className="text-[var(--mo-ink-muted)]">报告版本</span><select aria-label="选择报告版本" className="h-9 border border-input bg-background px-3 text-sm" value={selectedVersion} onChange={(event) => onChange(Number(event.target.value))}>{versions.map((version) => <option key={version.id} value={version.version}>版本 {version.version} · {REPORT_SNAPSHOT_STATUS_COPY[version.status] ?? version.status}</option>)}</select></label>
}
