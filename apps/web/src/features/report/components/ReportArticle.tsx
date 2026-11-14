import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { CANONICAL_REPORT_SECTION_KEYS, type ReportEvidenceIndexItem, type ReportSectionV3, type ReportSnapshot } from '@/types'

import { MechanismChapter } from '../mechanism/MechanismChapter'
import { PaperChapter } from '../papers/PaperChapter'
import { papersFromSnapshot } from '../papers/paperLabels'
import { citationTitles, markdownWithCitations, sectionCitations } from './reportCitations'
import type { PanelEvidenceRow, PanelSelection } from './ReportEvidencePanel'

/** 没有行内引用时，只列本章论断自己用到的依据；数量等同全库（>20）时不当作“本节依据”。 */
const SECTION_FALLBACK_MAX = 20
function fallbackEvidenceIds(section: ReportSectionV3): string[] {
  if (section.evidence_ids.length <= SECTION_FALLBACK_MAX) return section.evidence_ids
  const ids = [...new Set(section.claims.flatMap((claim) => claim.evidence_ids))]
  return ids.length > SECTION_FALLBACK_MAX ? [] : ids
}

function canonicalSections(sections: ReportSectionV3[]) {
  return sections.filter((section) => !section.hidden).sort((left, right) => CANONICAL_REPORT_SECTION_KEYS.indexOf(left.key) - CANONICAL_REPORT_SECTION_KEYS.indexOf(right.key))
}

const CLAIM_LABELS: Record<string, string> = {
  fact: '事实',
  inference: '推断',
  recommendation: '建议',
  pending: '待确认',
}

function visibleMarkdown(snapshot: ReportSnapshot, markdown: string): string {
  // 章节标题已由外层 h2 显示，去掉正文开头重复的 “## 1. 标题”。
  const body = markdown.replace(/^\s*##\s+[^\n]*\n+/, '')
  if (snapshot.reader_contract_version !== 'reader-support-v2') return body
  return body.replace(/\bsupport-[A-Za-z0-9_-]+\b/g, '')
}

export function ReportArticle({ taskId, snapshot, evidenceIndex = [], onOpenEvidence }: {
  taskId: string
  snapshot: ReportSnapshot
  evidenceIndex?: ReportEvidenceIndexItem[]
  onOpenEvidence?: (selection: PanelSelection) => void
}) {
  const papers = papersFromSnapshot(snapshot)
  const sections = canonicalSections(snapshot.sections)
  const reasons = [...new Set([...snapshot.pending_warnings, ...snapshot.dependency_warnings])]
  const gaps = snapshot.gap_summary?.gaps ?? []
  const warnings = snapshot.sections.filter((section) => section.warnings.length > 0)
  const hasRestrictions = snapshot.reader_ready !== true || reasons.length > 0 || warnings.length > 0 || gaps.length > 0 || Boolean(snapshot.gap_summary?.insufficient || snapshot.gap_summary?.contradicted || snapshot.gap_summary?.unverified_links)
  const evidenceById = new Map(evidenceIndex.map((item) => [item.evidence_id, item]))

  return <article className="mo-report-article" aria-label="研究报告正文">
    {hasRestrictions && <details className="m3-report-restrictions" aria-label="缺口与限制">
      <summary>缺口与限制 <span>{snapshot.reader_ready !== true ? '兼容草稿 · 不可确认' : '阅读前请核对适用边界'}</span></summary>
      <div className="m3-report-restrictions-body">
        {snapshot.gap_summary && <div className="mo-report-gaps"><p>相互冲突的论断：{snapshot.gap_summary.contradicted}</p><p>证据不足的论断：{snapshot.gap_summary.insufficient}</p><p>未核实的引用：{snapshot.gap_summary.unverified_links}</p></div>}
        {snapshot.reader_ready !== true && <><p className="mo-report-compatibility">这是旧版报告快照，仍可阅读，但尚未经过读者版叙事校验。</p><p className="mo-report-incomplete">该报告叙事不完整，不能作为最终确认版本。</p></>}
        {reasons.length > 0 && <ul>{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
        {warnings.map((section) => <div key={section.key}><Link to={`${routePaths.tasks.reportSection(taskId, section.key)}?version=${snapshot.version}`}>{section.title} · 查看章节限制</Link><ul>{section.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul></div>)}
        {gaps.length > 0 && <ul>{gaps.map((gap, index) => <li key={index}><Link to={`${routePaths.tasks.reportSection(taskId, gap.section_key)}?version=${snapshot.version}`}>{snapshot.sections.find((section) => section.key === gap.section_key)?.title ?? gap.section_key}</Link>：{gap.verdict === 'contradicted' ? '相互冲突' : '证据不足'} · 论断 {gap.claim_key}{gap.sentence_id ? ` · 语句 ${gap.sentence_id}` : ''}</li>)}</ul>}
      </div>
    </details>}
    {sections.map((section, index) => {
      const evidenceClaimIds = new Map<string, string>()
      section.claims.forEach((claim) => claim.evidence_ids.forEach((evidenceId) => evidenceClaimIds.set(evidenceId, claim.id)))
      const citations = sectionCitations(section, evidenceById)
      const panelRows: PanelEvidenceRow[] = citations.length > 0
        ? citations.map((item) => ({
          evidenceId: item.evidenceId,
          number: item.number,
          anchor: item.anchor,
          evidence: item.evidence,
          claimId: evidenceClaimIds.get(item.evidenceId),
        }))
        : fallbackEvidenceIds(section).map((id) => ({
          evidenceId: id,
          evidence: evidenceById.get(id),
          claimId: evidenceClaimIds.get(id),
        }))
      const showMechanism = index === 2 && (snapshot.mechanism?.repos.length ?? 0) > 0
      return [<section key={section.key} id={`report-section-${section.key}`} className="mo-report-article-section">
        <p className="mo-report-chapter-number">第 {String(index + 1).padStart(2, '0')} 章</p>
        <div className="m3-report-chapter-heading"><h2>{section.title}</h2><Link to={`${routePaths.tasks.reportSection(taskId, section.key)}?version=${snapshot.version}`}>单独阅读与改写</Link></div>
        {snapshot.reader_contract_version === 'reader-support-v2' && section.claims.length === 0 && (
          <p>来源、计划与缺口</p>
        )}
        {snapshot.reader_contract_version === 'reader-support-v2' && section.claims.length > 0 && (
          <p>{section.claims.map((claim) => CLAIM_LABELS[claim.label] ?? claim.label).join('、')}</p>
        )}
        <SafeMarkdown
          markdown={markdownWithCitations(visibleMarkdown(snapshot, section.markdown), citations)}
          citationTitles={citationTitles(citations)}
          className="mo-report-article-markdown"
          onCitationClick={(href) => onOpenEvidence?.({
            sectionKey: section.key,
            sectionTitle: section.title,
            rows: panelRows,
            activeAnchor: href.slice(1),
          })}
        />
        {panelRows.length > 0 && <p className="mo-report-evidence-row"><button type="button" onClick={() => onOpenEvidence?.({ sectionKey: section.key, sectionTitle: section.title, rows: panelRows })}>本节 {panelRows.length} 条依据 ›</button></p>}
      </section>,
      index === 2 ? <PaperChapter key="papers" papers={papers} /> : null,
      showMechanism && snapshot.mechanism ? <MechanismChapter key="mechanism" mechanism={snapshot.mechanism} figures={snapshot.mechanism_figures} papers={papers} evidenceById={evidenceById} taskId={taskId} reportVersion={snapshot.version} section={section.key} /> : null,
    ]
    })}
  </article>
}
