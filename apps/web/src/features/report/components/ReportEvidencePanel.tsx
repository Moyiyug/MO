import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { useNavigate } from 'react-router-dom'

import { EvidenceCard } from '@/components/common/EvidenceCard'
import type { CanonicalReportSectionKey, ReportEvidenceIndexItem } from '@/types'

import { ReportEvidenceLink } from './ReportEvidenceLink'
import { reportEvidencePath } from './reportEvidencePath'

export interface PanelEvidenceRow {
  evidenceId: string
  number?: number
  anchor?: string
  evidence?: ReportEvidenceIndexItem
  claimId?: string
}

export interface PanelSelection {
  sectionKey: CanonicalReportSectionKey
  sectionTitle: string
  rows: PanelEvidenceRow[]
  activeAnchor?: string
}

interface ReportEvidencePanelProps {
  taskId: string
  reportVersion: number
  selection: PanelSelection | null
  onClose: () => void
}

function ActiveRow({ active, children }: { active: boolean; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!active) return
    ref.current?.scrollIntoView?.({ block: 'nearest' })
  }, [active])
  return <div ref={ref}>{children}</div>
}

export function ReportEvidencePanel({ taskId, reportVersion, selection, onClose }: ReportEvidencePanelProps) {
  const navigate = useNavigate()
  if (!selection) {
    return <p className="mo-report-evidence-empty">点击正文里的 [n]，在这里查看依据。</p>
  }

  return (
    <div className="m3-report-evidence-panel">
      <p className="mb-2 text-sm text-m3-on-surface-variant">报告版本 {reportVersion} · 本版依据</p>
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold">{selection.sectionTitle} · {selection.rows.length} 条依据</h2>
        <button type="button" aria-label="关闭依据面板" onClick={onClose}>
          <X className="h-4 w-4" aria-hidden />
        </button>
      </div>
      <div className="mt-3">
        {selection.rows.map((row, index) => {
          const active = row.anchor === selection.activeAnchor
          return (
            <ActiveRow key={`${row.anchor ?? row.evidenceId}-${index}`} active={active}>
              {row.number != null && !row.evidence ? <p className="font-mono text-xs">[{row.number}]</p> : null}
              {row.evidence ? (
                <EvidenceCard
                  item={row.evidence}
                  active={active}
                  number={row.number}
                  onOpen={() => navigate(reportEvidencePath(
                    taskId,
                    reportVersion,
                    selection.sectionKey,
                    row.evidenceId,
                    row.claimId,
                    row.evidence?.relationship,
                  ))}
                />
              ) : (
                <ReportEvidenceLink
                  taskId={taskId}
                  reportVersion={reportVersion}
                  section={selection.sectionKey}
                  evidenceId={row.evidenceId}
                  claimId={row.claimId}
                  ordinal={index + 1}
                />
              )}
            </ActiveRow>
          )
        })}
      </div>
    </div>
  )
}
