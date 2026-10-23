import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { CANONICAL_REPORT_SECTION_KEYS, type ReportEvidenceIndexItem, type ReportSectionV3, type ReportSnapshot } from '@/types'

import { MechanismChapter } from '../mechanism/MechanismChapter'
import { PaperChapter } from '../papers/PaperChapter'
import { papersFromSnapshot } from '../papers/paperLabels'
import { citationTitles, markdownWithCitations, sectionCitations } from './reportCitations'
import type { PanelEvidenceRow, PanelSelection } from './ReportEvidencePanel'

const GAP_VERDICT_LABELS: Record<string, string> = {
  contradicted: '相互冲突',
  insufficient: '证据不足',
}

function gapGroups(snapshot: ReportSnapshot) {
  const titles = new Map(snapshot.sections.map((section) => [section.key, section.title]))
  const groups = new Map<string, { contradicted: number; insufficient: number }>()
  for (const gap of snapshot.gap_summary?.gaps ?? []) {
    const current = groups.get(gap.section_key) ?? { contradicted: 0, insufficient: 0 }
    if (gap.verdict === 'contradicted') current.contradicted += 1
    else current.insufficient += 1
    groups.set(gap.section_key, current)
  }
  return [...groups.entries()].map(([sectionKey, counts]) => ({
    sectionKey,
    title: titles.get(sectionKey as ReportSectionV3['key']) ?? sectionKey,
    ...counts,
  }))
}

/** 内部生成诊断（模型增强失败、截断等）不面向读者；只保留一条温和说明。 */
const INTERNAL_WARNING = /模型增强失败|generation failed|model response|sanitized|truncated|fallback|template/i

function readerWarnings(warnings: string[]): string[] {
  return warnings.filter((warning) => !INTERNAL_WARNING.test(warning))
}

/** 槽位流程实际用了多少标准句（provenance.slot_trace）；研究阶段的内部警告与报告正文无关。 */
function templateShare(snapshot: ReportSnapshot): number | null {
  const trace = snapshot.provenance?.slot_trace
  const llm = trace?.llm_sentences ?? 0
  const template = trace?.template_sentences ?? 0
  return llm + template > 0 ? Math.round((template / (llm + template)) * 100) : null
}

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
  const reasons = [...snapshot.pending_warnings, ...snapshot.dependency_warnings]
  const insufficient = snapshot.conclusion_status === 'insufficient'
  const evidenceById = new Map(evidenceIndex.map((item) => [item.evidence_id, item]))

  return <article className="mo-report-article" aria-label="研究报告正文">
    {snapshot.publication_level === 'reader_ready_with_gaps' && <section className="mo-report-gaps" role="status">
      <p className="mo-report-gaps-title">可阅读 · 有待补的证据缺口</p>
      <ul>
        <li>相互冲突的论断：{snapshot.gap_summary?.contradicted ?? 0}</li>
        <li>证据不足的论断：{snapshot.gap_summary?.insufficient ?? 0}</li>
      </ul>
      {gapGroups(snapshot).map((group) => <p key={group.sectionKey}>
        {group.title}：{[
          group.contradicted > 0 ? `${GAP_VERDICT_LABELS.contradicted} ${group.contradicted}` : '',
          group.insufficient > 0 ? `${GAP_VERDICT_LABELS.insufficient} ${group.insufficient}` : '',
        ].filter(Boolean).join('，')}
        {' '}
        <Link to={routePaths.tasks.reportSection(taskId, group.sectionKey)}>补研究</Link>
      </p>)}
    </section>}
    {(templateShare(snapshot) ?? 0) >= 15 && <p className="mo-report-section-note">ⓘ 约 {templateShare(snapshot)}% 的句子采用程序生成的标准表述（如清单、局限说明）：内容与证据逐字核对过，读起来可能略生硬。</p>}
    {snapshot.reader_ready !== true && <section className="mo-report-compatibility" role="status">
      这是旧版报告快照，仍可阅读，但尚未经过读者版叙事校验。
    </section>}
    {snapshot.reader_ready !== true && <section className="mo-report-incomplete" role="status">
      该报告叙事不完整，不能作为最终确认版本。
    </section>}
    {insufficient && <section className="mo-report-insufficient" aria-label="证据不足说明">
      <h2>为什么目前不能下最终结论</h2>
      <p>当前结论缺少足以支撑最终判断的证据。请优先补充直接实验、权威原始来源，或处理相互冲突的材料。</p>
      {reasons.length > 0 && <ul>{reasons.map((reason, reasonIndex) => <li key={`${reasonIndex}-${reason}`}>{reason}</li>)}</ul>}
    </section>}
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
        <h2>{section.title}</h2>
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
        {readerWarnings(section.warnings).length > 0 && <aside className="mo-report-section-note mo-report-section-note--list"><ul>{readerWarnings(section.warnings).map((warning, warningIndex) => <li key={`${warningIndex}-${warning}`}>{warning}</li>)}</ul></aside>}
        {panelRows.length > 0 && <p className="mo-report-evidence-row"><button type="button" onClick={() => onOpenEvidence?.({ sectionKey: section.key, sectionTitle: section.title, rows: panelRows })}>本节 {panelRows.length} 条依据 ›</button></p>}
      </section>,
      index === 2 ? <PaperChapter key="papers" papers={papers} /> : null,
      showMechanism && snapshot.mechanism ? <MechanismChapter key="mechanism" mechanism={snapshot.mechanism} figures={snapshot.mechanism_figures} papers={papers} evidenceById={evidenceById} taskId={taskId} reportVersion={snapshot.version} section={section.key} /> : null,
    ]
    })}
  </article>
}
