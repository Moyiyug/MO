import { MetricChip } from '@/components/common/visual'
import { Button } from '@/components/ui/button'
import { REPORT_SNAPSHOT_STATUS_COPY } from '@/lib/uiCopy'
import type { ReportConclusionStatus, ReportSnapshot } from '@/types'

const conclusionCopy: Record<ReportConclusionStatus, { label: string; detail: string; tone: 'green' | 'amber' | 'red' }> = {
  supported: { label: '结论有充分支持', detail: '关键判断已有可追溯证据支撑。', tone: 'green' },
  conditional: { label: '结论需附条件理解', detail: '结论依赖适用范围、假设或尚待复核的证据。', tone: 'amber' },
  insufficient: { label: '证据不足，暂不能形成最终结论', detail: '请补充直接实验、权威来源或解决现有证据冲突后再确认。', tone: 'red' },
}

const reportScopeCopy: Record<string, string> = {
  research_landscape: '研究全景',
  reproduction_review: '复现评估',
  method_selection: '方法选择',
  experiment_planning: '实验规划',
}

export function ReportArticleHeader({ snapshot, sectionCount, highlights = [], onExport, exporting = false }: {
  snapshot: ReportSnapshot
  sectionCount: number
  highlights?: string[]
  onExport?: () => void
  exporting?: boolean
}) {
  const conclusion = snapshot.conclusion_status
  const status = conclusion ? conclusionCopy[conclusion] : null

  return <header className="mo-report-article-header" data-atlas-code="R-06">
    <p className="mo-workbench-kicker text-xs font-medium text-[var(--mo-ink-muted)]">研究报告</p>
    <div className="mt-4 flex flex-wrap items-start justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold">研究报告</h1>
        <p className="mt-2 max-w-2xl text-sm text-[var(--mo-ink-muted)]">
          研究范围：{reportScopeCopy[snapshot.report_template] ?? '综合科研调研'}；覆盖 {sectionCount} 个研究章节 · 报告版本 {snapshot.version} · {snapshot.output_language === 'en' ? '英文输出' : '中文输出'}
        </p>
      </div>
      {snapshot.reading_time_minutes && <span className="mo-report-reading-time">预计阅读 {snapshot.reading_time_minutes} 分钟</span>}
    </div>
    <div className="mt-4 flex flex-wrap gap-2">
      <MetricChip label="快照状态" value={REPORT_SNAPSHOT_STATUS_COPY[snapshot.status] ?? snapshot.status} tone={snapshot.status === 'blocked' ? 'red' : snapshot.status === 'confirmed' ? 'green' : 'blue'} />
      <MetricChip label="章节" value={sectionCount} tone="slate" />
    </div>
    {highlights.length > 0 && <section className="mo-report-highlights" aria-label="三条要点">
      <h2>先看三条</h2>
      <ol>{highlights.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ol>
      {onExport && <Button type="button" variant="outline" size="sm" disabled={exporting} onClick={onExport} aria-label="导出本报告（Markdown）">导出 Markdown</Button>}
    </section>}
    {status && <section className={`mo-report-conclusion-status mo-report-conclusion-status--${status.tone}`} aria-label="结论状态">
      <strong>{status.label}</strong><p>{status.detail}</p>
    </section>}
  </header>
}
