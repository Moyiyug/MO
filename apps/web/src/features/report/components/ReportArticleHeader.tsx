import { REPORT_SNAPSHOT_STATUS_COPY } from '@/lib/uiCopy'
import type { ReportConclusionStatus, ReportSnapshot } from '@/types'

const conclusionCopy: Record<ReportConclusionStatus, { label: string; detail: string }> = {
  supported: { label: '结论有充分支持', detail: '关键判断已有可追溯证据支撑；适用范围以正文为准。' },
  conditional: { label: '结论需附条件理解', detail: '结论依赖适用范围、假设或尚待复核的证据。' },
  insufficient: { label: '证据不足，暂不能形成最终结论', detail: '本版记录证据边界与待解决问题，不代表完整复现或最终强推荐。是否可确认由本版质量评估决定。' },
}
const reportScopeCopy: Record<string, string> = {
  research_landscape: '研究全景', reproduction_review: '复现评估', method_selection: '方法选择', experiment_planning: '实验规划',
}

export function ReportArticleHeader({ snapshot, sectionCount }: { snapshot: ReportSnapshot; sectionCount: number }) {
  const status = snapshot.conclusion_status ? conclusionCopy[snapshot.conclusion_status] : null
  const conclusion = snapshot.sections.find((section) => section.key === 'conclusion' && !section.hidden && section.markdown.trim())
  return <header className="mo-report-article-header" data-atlas-code="R-06">
    <div className="m3-report-title-row"><h1>研究报告</h1><span className="m3-report-status">{REPORT_SNAPSHOT_STATUS_COPY[snapshot.status] ?? snapshot.status}</span></div>
    <p className="m3-report-scope">研究范围：{reportScopeCopy[snapshot.report_template] ?? '综合科研调研'} · {sectionCount} 个章节 · 报告版本 {snapshot.version} · {snapshot.output_language === 'en' ? '英文输出' : '中文输出'}</p>
    {status ? <div className="m3-report-conclusion" aria-label="结论状态" data-status={snapshot.conclusion_status}><strong>{status.label}</strong><p>{status.detail}</p></div> : <p className="m3-report-scope">本版未提供结构化结论状态，请结合正文与质量评估阅读。</p>}
    <div className="m3-report-reading-links">{conclusion ? <a href="#report-section-conclusion">阅读结论原文</a> : <span>暂无结论原文；不根据其他章节推测结论。</span>}{snapshot.reading_time_minutes ? <span>预计阅读 {snapshot.reading_time_minutes} 分钟</span> : null}</div>
  </header>
}
