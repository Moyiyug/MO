import { routePaths } from '@/app/routePaths'
import type { ReportResponse, ReportSection } from '@/types/report'

export type ReportViewMode =
  | 'reader-summary'
  | 'reader-full'
  | 'reader-section'
  | 'data-overview'
  | 'data-section'
  | 'evidence'

export function getReportViewMode(
  sectionKey?: string,
): ReportViewMode {
  if (sectionKey) return 'reader-section'
  return 'reader-summary'
}

export function sectionPath(taskId: string, sectionKey: string) {
  return routePaths.tasks.reportSection(taskId, sectionKey)
}

export function sectionDataPath(taskId: string, sectionKey: string) {
  void sectionKey
  return routePaths.tasks.section(taskId, 'artifacts')
}

export function getStructuredMarkdown(section: ReportSection): string | undefined {
  return section.structured_markdown ?? section.metadata?.structured_markdown
}

export function getPolishStatus(section: ReportSection): string {
  return String(
    section.polish_status ?? section.metadata?.polish_status ?? 'unknown',
  )
}

export function collectReportEvidenceIds(report: ReportResponse): string[] {
  const ids = report.sections.flatMap((section) => [
    ...(section.evidence_ids ?? []),
    ...section.claims.flatMap((claim) => claim.evidence_ids),
  ])
  return [...new Set(ids)]
}
