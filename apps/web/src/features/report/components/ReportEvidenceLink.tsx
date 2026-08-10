import { Link } from 'react-router-dom'

import type { CanonicalReportSectionKey, ReportEvidenceIndexItem, ReportEvidenceRelationship } from '@/types'

import { reportEvidencePath } from './reportEvidencePath'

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
