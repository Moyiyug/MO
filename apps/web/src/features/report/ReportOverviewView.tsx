import { useRef, useState } from 'react'
import { PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { exportReport } from '@/api/report'
import { useConfirmReportSnapshot, useRecheckReportQuality, useReportEvidenceIndex, useReportQuality, useReportVersion, useReportVersions } from '@/api/reportV3'
import { PageSkeleton } from '@/components/common/PageSkeleton'
import { QueryState } from '@/components/common/QueryState'
import { SupportingDrawer } from '@/components/common/SupportingDrawer'
import { CANONICAL_REPORT_SECTION_KEYS } from '@/types'

import { QualityGatePanel } from './components/QualityGatePanel'
import { readerContractSupported } from './readerContract'
import { ReportArticle } from './components/ReportArticle'
import { ReportEvidencePanel, type PanelSelection } from './components/ReportEvidencePanel'
import { ReportArticleHeader } from './components/ReportArticleHeader'
import { ReportConfirmBar } from './components/ReportConfirmBar'
import { ReportSectionNav } from './components/ReportSectionNav'
import { paperChapterVisible, papersFromSnapshot } from './papers/paperLabels'
import { ReportVersionPicker } from './components/ReportVersionPicker'
import { useActiveSection } from './useActiveSection'
import { useMediaQuery } from './useMediaQuery'

// ReportArticle owns SafeMarkdown rendering so the overview remains a reader-layout coordinator.

function requestedVersion(value: string | null): number | undefined {
  const version = Number(value)
  return value && Number.isInteger(version) && version > 0 ? version : undefined
}

function hasCanonicalNarrative(snapshot: { reader_ready?: boolean; sections: { key: string }[] }): boolean {
  return snapshot.reader_ready === true && CANONICAL_REPORT_SECTION_KEYS.every((key) => snapshot.sections.some((section) => section.key === key))
}

export function ReportOverviewView({ taskId }: { taskId: string }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const versionsQuery = useReportVersions(taskId)
  const selectedVersion = requestedVersion(searchParams.get('version')) ?? versionsQuery.data?.[0]?.version
  const snapshotQuery = useReportVersion(taskId, selectedVersion)
  const evidenceIndexQuery = useReportEvidenceIndex(taskId, selectedVersion)
  const qualityQuery = useReportQuality(taskId)
  const confirm = useConfirmReportSnapshot()
  const recheck = useRecheckReportQuality()
  const [exporting, setExporting] = useState(false)
  const [navCollapsed, setNavCollapsed] = useState(false)
  const [heldSelection, setHeldSelection] = useState<{ version: number; value: PanelSelection } | null>(null)
  const wide = useMediaQuery('(min-width: 1280px)')
  const threeColumns = useMediaQuery('(min-width: 1600px)')
  const selection = heldSelection && heldSelection.version === selectedVersion ? heldSelection.value : null
  const navIsCollapsed = navCollapsed || Boolean(wide && selection && !threeColumns)
  const evidenceLauncher = useRef<HTMLElement | null>(null)
  const closeEvidence = () => { setHeldSelection(null); evidenceLauncher.current?.focus({ preventScroll: true }) }
  const snapshot = snapshotQuery.data
  const hasMechanism = Boolean(snapshot?.mechanism?.repos?.length)
  const hasPapers = Boolean(snapshot && paperChapterVisible(papersFromSnapshot(snapshot)))
  const sectionIds = [
    ...(snapshot?.sections.map((section) => `report-section-${section.key}`) ?? []),
    ...(hasPapers ? ['report-section-papers'] : []),
    ...(hasMechanism ? ['report-section-mechanism'] : []),
  ]
  const activeId = useActiveSection(sectionIds)
  const evaluation = qualityQuery.data
  const qualityMatches = Boolean(snapshot && evaluation?.snapshot_id === snapshot.id && snapshot.quality_evaluation_id === evaluation.id)
  const narrativeComplete = Boolean(snapshot && hasCanonicalNarrative(snapshot))
  const deterministicGatePassed = evaluation?.deterministic_gate_passed === true
  const contractKnown = readerContractSupported(snapshot?.reader_contract_version)

  const confirmSnapshot = async () => {
    if (!snapshot || snapshot.status !== 'draft' || !contractKnown || !evaluation || !narrativeComplete || !qualityMatches || !deterministicGatePassed || evaluation.blocking_issues.length > 0) return
    try {
      await confirm.mutateAsync({ taskId, snapshotVersion: snapshot.version })
      toast.success(`已确认报告版本 ${snapshot.version}`)
    } catch {
      toast.error('暂未确认报告结果，请刷新本版报告核对状态。')
    }
  }

  const exportMarkdown = async () => {
    setExporting(true)
    try {
      await exportReport(taskId, snapshot?.version)
      toast.success('已导出 Markdown')
    } catch {
      toast.error('导出未完成，请重试导出本版报告。')
    } finally {
      setExporting(false)
    }
  }

  const recheckQuality = async () => {
    try {
      const result = await recheck.mutateAsync(taskId)
      if (result.blocking_issue_codes.length) toast.error('复检后仍有关键问题')
      else toast.success('复检通过，可以确认')
    } catch {
      toast.error('暂未确认复检结果，请刷新质量评估后核对。')
    }
  }

  return <QueryState
    isLoading={versionsQuery.isLoading || snapshotQuery.isLoading}
    isError={versionsQuery.isError || snapshotQuery.isError}
    error={versionsQuery.error ?? snapshotQuery.error}
    onRetry={() => { void versionsQuery.refetch(); void snapshotQuery.refetch() }}
    hasData={Boolean(versionsQuery.data?.length && snapshot)}
    isEmpty={!versionsQuery.data?.length || !snapshot}
    loadingSkeleton={<PageSkeleton variant="report" />}
    emptyTitle="报告尚未生成"
    emptyDescription="报告快照将在六类研究产物就绪后生成。"
  >
    {snapshot && versionsQuery.data && selectedVersion && <div className="mo-report-workspace m3-report min-w-0">
      <div className="mo-report-reader-layout" data-nav={navIsCollapsed ? 'collapsed' : 'open'} data-evidence={wide && selection ? 'open' : 'closed'}>
        <aside className="mo-report-reader-nav" data-collapsed={navIsCollapsed ? 'true' : 'false'}>
          <button type="button" aria-expanded={!navIsCollapsed} aria-label={navIsCollapsed ? '展开目录' : '收起目录'} onClick={() => { if (navIsCollapsed && selection && !threeColumns) setHeldSelection(null); setNavCollapsed(!navIsCollapsed) }}>
            {navIsCollapsed ? <PanelLeftOpen className="h-4 w-4" aria-hidden /> : <PanelLeftClose className="h-4 w-4" aria-hidden />}
          </button>
          <ReportSectionNav taskId={taskId} sections={snapshot.sections} version={snapshot.version} article hasMechanism={hasMechanism} hasPapers={hasPapers} activeKey={activeId?.replace('report-section-', '') ?? undefined} collapsed={navIsCollapsed} />
        </aside>
        <div className="m3-panel m3-report-doc min-w-0">
          <div className="mo-report-reader-version m3-report-toolbar" role="toolbar" aria-label="报告工具"><ReportVersionPicker versions={versionsQuery.data} selectedVersion={selectedVersion} onChange={(version) => setSearchParams((prev) => { const next = new URLSearchParams(prev); next.set('version', String(version)); return next })} /><a className="m3-report-review-link" href="#report-quality">质量与导出</a></div>
          <div className="m3-report-body"><ReportArticleHeader snapshot={snapshot} sectionCount={snapshot.sections.length} />
          {evidenceIndexQuery.isLoading && <p className="mt-4 text-sm text-m3-on-surface-variant">正在加载本版证据索引。</p>}
          {evidenceIndexQuery.isError && <section className="mt-4 rounded-[var(--m3-r-lg)] bg-m3-warn-surface text-m3-on-warn p-4"><p className="text-sm text-m3-on-warn">本版证据索引暂不可用；证据关系尚未标示。</p><button type="button" className="mt-2 text-sm text-m3-on-primary-container hover:underline" onClick={() => void evidenceIndexQuery.refetch()}>重试证据索引</button></section>}
          {!contractKnown && <p role="status">版本暂不支持</p>}
          <ReportArticle taskId={taskId} snapshot={snapshot} evidenceIndex={evidenceIndexQuery.data?.items} onOpenEvidence={(value) => { evidenceLauncher.current = document.activeElement instanceof HTMLElement ? document.activeElement : null; setHeldSelection({ version: snapshot.version, value }) }} />
          <section id="report-quality" className="mo-report-reader-controls" aria-label="报告质量与确认">
            {qualityMatches && evaluation ? <QualityGatePanel taskId={taskId} reportVersion={snapshot.version} evaluation={evaluation} evidenceIndex={evidenceIndexQuery.data?.items} onRecheck={() => void recheckQuality()} recheckPending={recheck.isPending} /> : <section className="rounded-xl bg-m3-error-surface p-4"><h2 className="font-semibold text-m3-on-error-container">所选版本没有匹配的质量评估</h2><p className="mt-2 text-sm text-m3-on-error-container">当前版本不能使用其他快照的质量评估进行确认。</p></section>}
            <ReportConfirmBar snapshotVersion={snapshot.version} blocked={!contractKnown || !narrativeComplete || !deterministicGatePassed || Boolean(evaluation?.blocking_issues.length)} qualityMatches={qualityMatches && narrativeComplete && deterministicGatePassed && contractKnown} status={snapshot.status} pending={confirm.isPending} onConfirm={() => void confirmSnapshot()} onExport={() => void exportMarkdown()} exportPending={exporting} onRecheck={() => void recheckQuality()} recheckPending={recheck.isPending} />
          </section>
          </div>
        </div>
        {wide && selection && <aside className="mo-report-evidence-rail m3-panel m3-report-side" aria-label="依据">
          <ReportEvidencePanel taskId={taskId} reportVersion={snapshot.version} selection={selection} onClose={closeEvidence} />
        </aside>}
      </div>
      {!wide && selection && <SupportingDrawer open onClose={closeEvidence} title="本节依据">
        <ReportEvidencePanel taskId={taskId} reportVersion={snapshot.version} selection={selection} onClose={closeEvidence} />
      </SupportingDrawer>}
    </div>}
  </QueryState>
}
