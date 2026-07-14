import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { cn } from '@/lib/utils'
import type { CanonicalReportSectionKey, ReportSectionV3 } from '@/types'

export function ReportSectionNav({ taskId, sections, version, selectedKey }: {
  taskId: string
  sections: ReportSectionV3[]
  version: number
  selectedKey?: CanonicalReportSectionKey
}) {
  return <nav aria-label="报告章节" className="mo-report-section-index border-y border-[var(--mo-line)]"><ol>{sections.map((section, index) => <li key={section.key} className="border-b border-[var(--mo-line)] last:border-b-0"><Link to={`${routePaths.tasks.reportSection(taskId, section.key)}?${new URLSearchParams({ version: String(version) })}`} aria-current={selectedKey === section.key ? 'page' : undefined} className={cn('grid grid-cols-[2.5rem_minmax(0,1fr)] gap-2 px-3 py-3 text-sm transition-colors', selectedKey === section.key && 'font-semibold')}><span className="mo-report-section-number font-mono text-xs">{String(index + 1).padStart(2, '0')}</span><span>{section.title}</span></Link></li>)}</ol></nav>
}
