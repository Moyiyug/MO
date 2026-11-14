import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { cn } from '@/lib/utils'
import { CANONICAL_REPORT_SECTION_KEYS, type CanonicalReportSectionKey, type ReportSectionV3 } from '@/types'

export function ReportSectionNav({ taskId, sections, version, selectedKey, article, hasMechanism = false, hasPapers = false, activeKey, collapsed = false }: {
  taskId: string
  sections: ReportSectionV3[]
  version: number
  selectedKey?: CanonicalReportSectionKey
  article?: boolean
  /** Only list the mechanism chapter when the report actually has one. */
  hasMechanism?: boolean
  /** Only list the paper chapter when the report actually has one. */
  hasPapers?: boolean
  activeKey?: string
  collapsed?: boolean
}) {
  const orderedSections = sections.filter((section) => !section.hidden).sort((left, right) => CANONICAL_REPORT_SECTION_KEYS.indexOf(left.key) - CANONICAL_REPORT_SECTION_KEYS.indexOf(right.key))
  const items: Array<{ key: string; title: string; number: string; href: string; current: boolean; hash: boolean }> = orderedSections.map((section, index) => ({
    key: section.key,
    title: section.title,
    number: String(index + 1).padStart(2, '0'),
    href: article ? `#report-section-${section.key}` : `${routePaths.tasks.reportSection(taskId, section.key)}?${new URLSearchParams({ version: String(version) })}`,
    current: article ? section.key === activeKey : selectedKey === section.key,
    hash: false,
  }))
  const insertAt = Math.min(3, items.length)
  if (hasPapers) items.splice(insertAt, 0, {
    key: 'papers',
    title: '论文怎么说',
    number: '专题',
    href: article ? '#report-section-papers' : `${routePaths.tasks.section(taskId, 'report')}?version=${version}#report-section-papers`,
    current: article ? 'papers' === activeKey : false,
    hash: Boolean(article),
  })
  if (hasMechanism) items.splice(Math.min(insertAt + (hasPapers ? 1 : 0), items.length), 0, {
    key: 'mechanism',
    title: '它内部怎么运作',
    number: '专题',
    href: article ? '#report-section-mechanism' : `${routePaths.tasks.section(taskId, 'report')}?version=${version}#report-section-mechanism`,
    current: article ? 'mechanism' === activeKey : false,
    hash: Boolean(article),
  })
  const anchorLink = (item: { hash: boolean }) => Boolean(article) || item.hash
  const label = (item: { number: string; title: string }) => (
    <>
      <span className="mo-report-section-number">{item.number}</span>
      <span className="mo-report-toc-title" hidden={collapsed ? true : undefined}>{item.title}</span>
    </>
  )
  return (
    <nav aria-label="报告章节" className={cn('mo-report-section-index', article && 'mo-report-section-index--article')}>
      <details className="mo-report-section-mobile">
        <summary>章节目录</summary>
        <ol>{items.map((item) => <li key={item.key}>{anchorLink(item) ? <a href={item.href}>{item.number} · {item.title}</a> : <Link to={item.href}>{item.number} · {item.title}</Link>}</li>)}</ol>
      </details>
      <ol className="mo-report-section-desktop">
        {items.map((item) => (
          <li key={item.key}>
            {anchorLink(item) ? (
              <a href={item.href} title={item.title} aria-current={item.current ? 'location' : undefined} className="mo-report-toc-link">
                {label(item)}
              </a>
            ) : (
              <Link to={item.href} title={item.title} aria-current={item.current ? 'page' : undefined} className="mo-report-toc-link">
                {label(item)}
              </Link>
            )}
          </li>
        ))}
      </ol>
    </nav>
  )
}
