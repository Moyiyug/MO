import { cardText } from '@/lib/cardText'
import { useEffect, useRef, useState } from 'react'
import { ExternalLink, RefreshCcw } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { useRegenerateReportSection, useReportEvidenceIndex, useReportVersion, useReportVersions } from '@/api/reportV3'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { regenerationDraftKey, useRegenerationUiStore } from '@/stores/regenerationUiStore'
import { ClaimLabel } from '@/components/common/ClaimLabel'
import { QueryState } from '@/components/common/QueryState'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { Button } from '@/components/ui/button'
import { ARTIFACT_PRESENTATIONS } from '@/features/research-artifacts/artifactPresentation'
import type { CanonicalReportSectionKey, RegenerateSectionRequest } from '@/types'

import { ReportEvidenceLink } from './components/ReportEvidenceLink'
import { ReportSectionNav } from './components/ReportSectionNav'
import { paperChapterVisible, papersFromSnapshot } from './papers/paperLabels'
import { ReportVersionPicker } from './components/ReportVersionPicker'
import { SectionRegenerateDialog } from './components/SectionRegenerateDialog'

// ReportEvidenceLink supersedes the legacy evidencePath helper while preserving exact report context.

function parseVersion(value: string | null): number | undefined {
  const version = Number(value)
  return value && Number.isInteger(version) && version > 0 ? version : undefined
}

export function ReportSectionReviewView({ taskId, sectionKey }: { taskId: string; sectionKey: CanonicalReportSectionKey }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const [regenerateOpen, setRegenerateOpen] = useState(false)
  const [regenerationBase, setRegenerationBase] = useState<number | null>(null)
  const foreground = useRef(false)
  useEffect(() => { foreground.current = regenerateOpen; return () => { foreground.current = false } }, [regenerateOpen])
  const retainedDraft = useRegenerationUiStore((state) => state.drafts[regenerationDraftKey(taskId, 'section', sectionKey)])
  const versionsQuery = useReportVersions(taskId)
  const selectedVersion = parseVersion(searchParams.get('version')) ?? versionsQuery.data?.[0]?.version
  const snapshotQuery = useReportVersion(taskId, selectedVersion)
  const evidenceIndexQuery = useReportEvidenceIndex(taskId, selectedVersion)
  const regenerate = useRegenerateReportSection()
  const snapshot = snapshotQuery.data
  const section = snapshot?.sections.find((candidate) => candidate.key === sectionKey)
  const artifactReference = snapshot?.artifact_references.find((reference) => reference.artifact_type === section?.primary_artifact_type)
  const latestVersion = versionsQuery.data?.[0]?.version
  const isLatestVersion = Boolean(snapshot && latestVersion === snapshot.version)
  const evidenceById = new Map(evidenceIndexQuery.data?.items.map((item) => [item.evidence_id, item]))

  const regenerateSection = (payload: RegenerateSectionRequest) => regenerate.mutateAsync({ taskId, sectionKey, payload })
  const showResult = (result: import('@/types').RegenerationResult) => {
    if (!foreground.current) return false
    setRegenerateOpen(false)
    setRegenerationBase(null)
    setSearchParams((prev) => { const next = new URLSearchParams(prev); next.set('version', String(result.snapshot.version)); return next })
    toast.success(`已创建报告版本 ${result.snapshot.version}`)
    return true
  }
  const reloadBase = async () => {
    const latest = await versionsQuery.refetch()
    if (latest.isError) throw latest.error
    const version = latest.data?.reduce((highest, entry) => Math.max(highest, entry.version), 0)
    if (!version) throw new Error('No report version')
    if (foreground.current) setSearchParams((prev) => { const next = new URLSearchParams(prev); next.set('version', String(version)); return next })
    return { baseVersion: version, reportVersion: version }
  }

  return <QueryState
    isLoading={versionsQuery.isLoading || snapshotQuery.isLoading}
    isError={versionsQuery.isError || snapshotQuery.isError}
    error={versionsQuery.error ?? snapshotQuery.error}
    onRetry={() => { void versionsQuery.refetch(); void snapshotQuery.refetch() }}
    hasData={Boolean(snapshot && section)}
    isEmpty={!snapshot || !section}
    emptyTitle="报告章节不存在"
    emptyDescription="当前快照未包含该章节，可返回报告总览。"
    emptyAction={{ label: '返回报告总览', href: routePaths.tasks.section(taskId, 'report') }}
  >
    {snapshot && section && versionsQuery.data && selectedVersion && <div className="m3-report-section-page min-w-0">
      <header className="pt-1"><div className="flex flex-wrap items-start justify-between gap-4"><div><p className="m3-sheet-label text-m3-primary">报告章节</p><h1 className="mt-2 text-2xl font-semibold">{section.title}</h1><p className="mt-2 text-sm text-m3-on-surface-variant">报告版本 {snapshot.version} · 主产物 {ARTIFACT_PRESENTATIONS[section.primary_artifact_type].label}</p>{!isLatestVersion && <p className="mt-2 text-sm text-m3-on-warn">历史版本仅供阅读；已提交的再生成仍可继续核对，新反馈请切回最新版本。</p>}</div><div className="flex flex-wrap items-center gap-2"><ReportVersionPicker versions={versionsQuery.data} selectedVersion={selectedVersion} onChange={(version) => setSearchParams((prev) => { const next = new URLSearchParams(prev); next.set('version', String(version)); return next })} /><Button type="button" onClick={() => { setRegenerationBase(retainedDraft?.baseVersion ?? snapshot.version); setRegenerateOpen(true) }} disabled={!retainedDraft && (!isLatestVersion || regenerate.isPending)}><RefreshCcw className="h-4 w-4" aria-hidden />{retainedDraft ? '继续本次再生成' : '定向再生成本节'}</Button></div></div></header>

      {!regenerateOpen && retainedDraft && (retainedDraft.pending || retainedDraft.issue || retainedDraft.resultKey) && <ActionFeedback state={retainedDraft.pending ? 'pending' : retainedDraft.resultKey ? 'success' : retainedDraft.issue!.state} description={retainedDraft.resultKey ? '离开期间已收到新版本，继续本次再生成可查看结果。' : retainedDraft.issue?.description ?? '本次操作仍在进行，返回后继续核对；不会自动开始新一轮。'} />}
      <div className="m3-report-section-layout"><aside className="m3-report-section-nav"><Link to={`${routePaths.tasks.section(taskId, 'report')}?${new URLSearchParams({ version: String(snapshot.version) })}`} className="mb-3 inline-block text-sm text-m3-on-primary-container hover:underline">返回报告总览</Link><ReportSectionNav taskId={taskId} sections={snapshot.sections} version={snapshot.version} selectedKey={sectionKey} hasMechanism={Boolean(snapshot.mechanism?.repos?.length)} hasPapers={paperChapterVisible(papersFromSnapshot(snapshot))} /></aside><article className="m3-report-section-reading min-w-0" aria-label="报告章节正文"><SafeMarkdown markdown={section.markdown} />
        {evidenceIndexQuery.isLoading && <p className="mt-4 text-sm text-m3-on-surface-variant">正在加载本版证据索引。</p>}
        {evidenceIndexQuery.isError && <section className="mt-4 rounded-[var(--m3-r-lg)] bg-m3-warn-surface text-m3-on-warn p-4"><p className="text-sm text-m3-on-warn">本版证据索引暂不可用；证据关系尚未标示。</p><button type="button" className="mt-2 text-sm text-m3-on-primary-container hover:underline" onClick={() => void evidenceIndexQuery.refetch()}>重试证据索引</button></section>}
        {section.warnings.length > 0 && <section className="mt-6 rounded-[var(--m3-r-lg)] bg-m3-warn-surface text-m3-on-warn p-4"><h2 className="font-semibold text-m3-on-warn">本节警告</h2><ul className="mt-2 list-inside list-disc text-sm">{section.warnings.map((warning, warningIndex) => <li key={`${warningIndex}-${warning}`}>{warning}</li>)}</ul></section>}
        <section className="mt-7 border-t border-m3-outline-variant pt-5"><h2 className="text-lg font-semibold">论断</h2>{section.claims.length === 0 ? <p className="mt-2 text-sm text-m3-on-warn">本节尚无独立论断。</p> : <div className="mt-3 space-y-3">{section.claims.map((claim) => <article key={claim.id} className="m3-report-claim"><div className="flex flex-wrap items-center gap-2"><ClaimLabel label={claim.label} />{claim.requires_user_review && <span className="text-xs text-m3-on-warn">需要用户复核</span>}</div><p className="mt-2 text-sm">{cardText(claim.claim)}</p><div className="mt-3 flex flex-wrap gap-2">{claim.evidence_ids.map((id, index) => <ReportEvidenceLink key={id} taskId={taskId} reportVersion={snapshot.version} section={section.key} evidenceId={id} claimId={claim.id} evidence={evidenceById.get(id)} ordinal={index + 1} />)}</div></article>)}</div>}</section>
      </article><aside className="m3-report-section-evidence" aria-label="本节依据"><p className="text-xs font-medium text-m3-on-surface-variant">本节依据</p><h2 className="mt-2 font-semibold">证据与产物</h2>{artifactReference && <Link to={`${routePaths.tasks.section(taskId, 'artifacts')}?${new URLSearchParams({ artifact: artifactReference.artifact_type, version: String(artifactReference.version) })}`} className="mt-3 inline-flex items-center gap-1 text-sm text-m3-on-primary-container hover:underline">{ARTIFACT_PRESENTATIONS[artifactReference.artifact_type].label} · 版本 {artifactReference.version}<ExternalLink className="h-3 w-3" aria-hidden /></Link>}<div className="mt-4 flex flex-col items-start gap-2">{section.evidence_ids.length === 0 ? <span className="text-sm text-m3-on-warn">暂无证据</span> : section.evidence_ids.map((id, index) => <ReportEvidenceLink key={id} taskId={taskId} reportVersion={snapshot.version} section={section.key} evidenceId={id} evidence={evidenceById.get(id)} ordinal={index + 1} />)}</div></aside></div>

      {regenerationBase !== null && <SectionRegenerateDialog key={`${taskId}:${sectionKey}`} taskId={taskId} open={regenerateOpen} sectionKey={sectionKey} sectionTitle={section.title} baseVersion={regenerationBase ?? snapshot.version} onOpenChange={setRegenerateOpen} onRegenerate={regenerateSection} onComplete={showResult} onReloadBase={reloadBase} onDiscard={() => { setRegenerateOpen(false); setRegenerationBase(null) }} />}
    </div>}
  </QueryState>
}
