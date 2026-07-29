import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { CANONICAL_REPORT_SECTION_KEYS, type ReportEvidenceIndexItem, type ReportSectionV3, type ReportSnapshot } from '@/types'

import { ReportEvidenceLink } from './ReportEvidenceLink'

function canonicalSections(sections: ReportSectionV3[]) {
  return [...sections].sort((left, right) => CANONICAL_REPORT_SECTION_KEYS.indexOf(left.key) - CANONICAL_REPORT_SECTION_KEYS.indexOf(right.key))
}

export function ReportArticle({ taskId, snapshot, evidenceIndex = [] }: { taskId: string; snapshot: ReportSnapshot; evidenceIndex?: ReportEvidenceIndexItem[] }) {
  const sections = canonicalSections(snapshot.sections)
  const reasons = [...snapshot.pending_warnings, ...snapshot.dependency_warnings]
  const insufficient = snapshot.conclusion_status === 'insufficient'
  const evidenceById = new Map(evidenceIndex.map((item) => [item.evidence_id, item]))

  return <article className="mo-report-article" aria-label="研究报告正文">
    {snapshot.reader_ready !== true && <section className="mo-report-compatibility" role="status">
      这是旧版报告快照，仍可阅读，但尚未经过读者版叙事校验。
    </section>}
    {snapshot.reader_ready !== true && <section className="mo-report-incomplete" role="status">
      该报告叙事不完整，不能作为最终确认版本。
    </section>}
    {insufficient && <section className="mo-report-insufficient" aria-label="证据不足说明">
      <h2>为什么目前不能下最终结论</h2>
      <p>当前结论缺少足以支撑最终判断的证据。请优先补充直接实验、权威原始来源，或处理相互冲突的材料。</p>
      {reasons.length > 0 && <ul>{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
    </section>}
    {sections.map((section, index) => {
      const evidenceClaimIds = new Map<string, string>()
      section.claims.forEach((claim) => claim.evidence_ids.forEach((evidenceId) => evidenceClaimIds.set(evidenceId, claim.id)))
      return <section key={section.key} id={`report-section-${section.key}`} className="mo-report-article-section">
        <p className="mo-report-chapter-number">第 {String(index + 1).padStart(2, '0')} 章</p>
        <h2>{section.title}</h2>
        <SafeMarkdown markdown={section.markdown} className="mo-report-article-markdown" />
        {section.warnings.length > 0 && <aside className="mo-report-section-warning"><strong>阅读提示</strong><ul>{section.warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul></aside>}
        {section.evidence_ids.length > 0 && <div className="mo-report-evidence-list" aria-label={`${section.title}的章节证据`}>
          {section.evidence_ids.map((evidenceId, evidenceIndex) => <ReportEvidenceLink key={evidenceId} taskId={taskId} reportVersion={snapshot.version} section={section.key} evidenceId={evidenceId} claimId={evidenceClaimIds.get(evidenceId)} evidence={evidenceById.get(evidenceId)} ordinal={evidenceIndex + 1} />)}
        </div>}
      </section>
    })}
  </article>
}
