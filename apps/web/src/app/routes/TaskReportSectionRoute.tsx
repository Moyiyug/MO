import { useParams } from 'react-router-dom'

import { ReportSectionReviewView } from '@/features/report/ReportSectionReviewView'
import { CANONICAL_REPORT_SECTION_KEYS, type CanonicalReportSectionKey } from '@/types'

function isSectionKey(value: string | undefined): value is CanonicalReportSectionKey {
  return Boolean(value && (CANONICAL_REPORT_SECTION_KEYS as readonly string[]).includes(value))
}

export function TaskReportSectionRoute() {
  const { taskId, sectionKey } = useParams<{ taskId: string; sectionKey: string }>()
  if (!taskId || !isSectionKey(sectionKey)) throw new Response('Report section not found', { status: 404 })
  return <ReportSectionReviewView key={`${taskId}:${sectionKey}`} taskId={taskId} sectionKey={sectionKey} />
}
