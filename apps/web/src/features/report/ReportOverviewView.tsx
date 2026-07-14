import { useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { useConfirmReportSnapshot, useReportQuality, useReportVersion, useReportVersions } from '@/api/reportV3'
import { QueryState } from '@/components/common/QueryState'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { MetricChip } from '@/components/common/visual'
import { REPORT_SNAPSHOT_STATUS_COPY } from '@/lib/uiCopy'

import { QualityGatePanel } from './components/QualityGatePanel'
import { ReportConfirmBar } from './components/ReportConfirmBar'
import { ReportSectionNav } from './components/ReportSectionNav'
import { ReportVersionPicker } from './components/ReportVersionPicker'

function requestedVersion(value: string | null): number | undefined {
  const version = Number(value)
  return value && Number.isInteger(version) && version > 0 ? version : undefined
}

export function ReportOverviewView({ taskId }: { taskId: string }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const versionsQuery = useReportVersions(taskId)
  const selectedVersion = requestedVersion(searchParams.get('version')) ?? versionsQuery.data?.[0]?.version
  const snapshotQuery = useReportVersion(taskId, selectedVersion)
  const qualityQuery = useReportQuality(taskId)
  const confirm = useConfirmReportSnapshot()
  const snapshot = snapshotQuery.data
  const evaluation = qualityQuery.data
  const qualityMatches = Boolean(snapshot && evaluation?.snapshot_id === snapshot.id)
  const conclusion = snapshot?.sections.find((section) => section.key === 'conclusion')

  const confirmSnapshot = async () => {
    if (!snapshot || !qualityMatches || evaluation!.blocking_issues.length > 0) return
    try {
      await confirm.mutateAsync({ taskId, snapshotVersion: snapshot.version })
      toast.success(`已确认报告版本 ${snapshot.version}`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '确认报告失败')
    }
  }

  return <QueryState
    isLoading={versionsQuery.isLoading || snapshotQuery.isLoading}
    isError={versionsQuery.isError || snapshotQuery.isError}
    error={versionsQuery.error ?? snapshotQuery.error}
    onRetry={() => { void versionsQuery.refetch(); void snapshotQuery.refetch() }}
    isEmpty={!versionsQuery.data?.length || !snapshot}
    emptyTitle="报告尚未生成"
    emptyDescription="报告快照将在六类研究产物就绪后生成。"
  >
    {snapshot && versionsQuery.data && selectedVersion && <main className="mo-page-shell mo-report-workspace min-w-0 py-6">
      <header className="mo-workbench-header" data-atlas-code="R-06"><div className="flex flex-wrap items-start justify-between gap-4"><div><p className="mo-workbench-kicker font-mono text-xs uppercase">REPORT SNAPSHOT / REVIEW</p><h1 className="mt-2 text-2xl font-semibold">报告审阅</h1><p className="mt-2 text-sm text-[var(--mo-ink-muted)]">当前版本 {snapshot.version}</p></div><ReportVersionPicker versions={versionsQuery.data} selectedVersion={selectedVersion} onChange={(version) => setSearchParams({ version: String(version) })} /></div><div className="mt-4 flex flex-wrap gap-2"><MetricChip label="快照状态" value={REPORT_SNAPSHOT_STATUS_COPY[snapshot.status] ?? snapshot.status} tone={snapshot.status === 'blocked' ? 'red' : snapshot.status === 'confirmed' ? 'green' : 'blue'} /><MetricChip label="章节" value={snapshot.sections.length} tone="slate" /><MetricChip label="产物引用" value={snapshot.artifact_references.length} tone="blue" /></div></header>

      <div className="mt-6 grid gap-6 xl:grid-cols-[17rem_minmax(0,1fr)]"><aside><p className="mb-3 font-mono text-xs uppercase text-blue-700">SECTION INDEX</p><ReportSectionNav taskId={taskId} sections={snapshot.sections} version={snapshot.version} /></aside><div className="min-w-0 space-y-7">
        {(snapshot.pending_warnings.length > 0 || snapshot.dependency_warnings.length > 0) && <section className="border-l-2 border-amber-500 bg-amber-50/55 p-4"><h2 className="font-semibold text-amber-950">待复核与依赖警告</h2><ul className="mt-2 list-inside list-disc space-y-1 text-sm text-amber-950">{[...snapshot.pending_warnings, ...snapshot.dependency_warnings].map((warning) => <li key={warning}>{warning}</li>)}</ul></section>}

        <section className="mo-report-preview" aria-labelledby="report-preview-title"><h2 id="report-preview-title" className="text-lg font-semibold">结论预览</h2><div className="mt-3 border-y border-[var(--mo-line)] py-5">{conclusion ? <SafeMarkdown markdown={conclusion.markdown} /> : <p className="text-sm text-amber-800">结论章节待补充。</p>}</div></section>

        {qualityMatches && evaluation ? <QualityGatePanel taskId={taskId} evaluation={evaluation} /> : <section className="border-l-2 border-red-500 bg-red-50/60 p-4"><h2 className="font-semibold text-red-950">所选版本没有匹配的质量评估</h2><p className="mt-2 text-sm text-red-900">{qualityQuery.isError ? '质量评估加载失败，可稍后重试。' : '当前 API 返回的质量评估属于其他快照，不会用它确认历史版本。'}</p></section>}

        <ReportConfirmBar snapshotVersion={snapshot.version} blocked={Boolean(evaluation?.blocking_issues.length)} qualityMatches={qualityMatches} status={snapshot.status} pending={confirm.isPending} onConfirm={() => void confirmSnapshot()} />
      </div></div>
    </main>}
  </QueryState>
}
