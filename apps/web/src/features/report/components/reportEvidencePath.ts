import { routePaths } from '@/app/routePaths'
import type { CanonicalReportSectionKey, ReportEvidenceRelationship } from '@/types'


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
