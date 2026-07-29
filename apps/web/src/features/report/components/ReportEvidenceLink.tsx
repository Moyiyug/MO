import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import type { CanonicalReportSectionKey, ReportEvidenceIndexItem, ReportEvidenceRelationship } from '@/types'

export function reportEvidencePath(
  taskId: string,
  reportVersion: number,
  section: CanonicalReportSectionKey,
  evidenceId: string,
  claimId?: string,
  relationship?: ReportEvidenceRelationship,
): string {
  const params = new URLSearchParams({
    reportVersion: String(reportVersion),
    section,
    evidence: evidenceId,
    ...(claimId ? { claim: claimId } : {}),
    ...(relationship ? { relationship } : {}),
  })
  return `${routePaths.tasks.section(taskId, 'evidence')}?${params}`
}

export function ReportEvidenceLink({
  taskId,
  reportVersion,
  section,
  evidenceId,
  claimId,
  relationship,
  evidence,
  ordinal,
}: {
  taskId: string
  reportVersion: number
  section: CanonicalReportSectionKey
  evidenceId: string
  claimId?: string
  relationship?: ReportEvidenceRelationship
  evidence?: ReportEvidenceIndexItem
  ordinal: number
}) {
  const label = evidence ? `证据 ${evidence.reader_ref} · ${evidence.source_title}` : `查看本节证据 ${ordinal}`
  const resolvedRelationship = relationship ?? evidence?.relationship
  return <Link
    to={reportEvidencePath(taskId, reportVersion, section, evidenceId, claimId, resolvedRelationship)}
    className="mo-report-evidence-link"
  >
    {label}
  </Link>
}
