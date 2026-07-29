import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { cn } from '@/lib/utils'
import { CANONICAL_REPORT_SECTION_KEYS, type CanonicalReportSectionKey, type ReportSectionV3 } from '@/types'

export function ReportSectionNav({ taskId, sections, version, selectedKey, article }: {
  taskId: string
  sections: ReportSectionV3[]
  version: number
  selectedKey?: CanonicalReportSectionKey
  article?: boolean
}) {
  const orderedSections = [...sections].sort((left, right) => CANONICAL_REPORT_SECTION_KEYS.indexOf(left.key) - CANONICAL_REPORT_SECTION_KEYS.indexOf(right.key))
  const destination = (section: ReportSectionV3) => article ? `#report-section-${section.key}` : `${routePaths.tasks.reportSection(taskId, section.key)}?${new URLSearchParams({ version: String(version) })}`
  const mobileLink = (section: ReportSectionV3, index: number) => article ? <a href={destination(section)}>{String(index + 1).padStart(2, '0')} · {section.title}</a> : <Link to={destination(section)}>{String(index + 1).padStart(2, '0')} · {section.title}</Link>
  return <nav aria-label="报告章节" className={cn('mo-report-section-index border-y border-[var(--mo-line)]', article && 'mo-report-section-index--article')}><details className="mo-report-section-mobile"><summary>章节目录</summary><ol>{orderedSections.map((section, index) => <li key={section.key}>{mobileLink(section, index)}</li>)}</ol></details><ol className="mo-report-section-desktop">{orderedSections.map((section, index) => <li key={section.key} className="border-b border-[var(--mo-line)] last:border-b-0">{article ? <a href={destination(section)} className="grid grid-cols-[2.5rem_minmax(0,1fr)] gap-2 px-3 py-3 text-sm transition-colors"><span className="mo-report-section-number font-mono text-xs">{String(index + 1).padStart(2, '0')}</span><span>{section.title}</span></a> : <Link to={destination(section)} aria-current={selectedKey === section.key ? 'page' : undefined} className={cn('grid grid-cols-[2.5rem_minmax(0,1fr)] gap-2 px-3 py-3 text-sm transition-colors', selectedKey === section.key && 'font-semibold')}><span className="mo-report-section-number font-mono text-xs">{String(index + 1).padStart(2, '0')}</span><span>{section.title}</span></Link>}</li>)}</ol></nav>
}
