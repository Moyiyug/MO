import type { ReportSnapshotSummary } from '@/types'
import { REPORT_SNAPSHOT_STATUS_COPY } from '@/lib/uiCopy'

export function ReportVersionPicker({ versions, selectedVersion, onChange }: {
  versions: ReportSnapshotSummary[]
  selectedVersion: number
  onChange: (version: number) => void
}) {
  return <label className="mo-report-version"><span className="sr-only">报告版本</span><select aria-label="选择报告版本" className="mo-filter-select" value={selectedVersion} onChange={(event) => onChange(Number(event.target.value))}>{versions.map((version) => <option key={version.id} value={version.version}>版本 {version.version} · {REPORT_SNAPSHOT_STATUS_COPY[version.status] ?? version.status}</option>)}</select></label>
}
