import { cardText } from '@/lib/cardText'
import { useState } from 'react'
import { ExternalLink, RefreshCcw } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { useRegenerateReportSection, useReportEvidenceIndex, useReportVersion, useReportVersions } from '@/api/reportV3'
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

  const regenerateSection = async (payload: RegenerateSectionRequest) => {
    try {
      const result = await regenerate.mutateAsync({ taskId, sectionKey, payload })
      setRegenerateOpen(false)
      setSearchParams({ version: String(result.snapshot.version) })
      toast.success(`已创建报告版本 ${result.snapshot.version}`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '本节再生成失败')
      throw error
    }
  }

  return <QueryState
    isLoading={versionsQuery.isLoading || snapshotQuery.isLoading}
    isError={versionsQuery.isError || snapshotQuery.isError}
    error={versionsQuery.error ?? snapshotQuery.error}
    onRetry={() => { void versionsQuery.refetch(); void snapshotQuery.refetch() }}
    isEmpty={!snapshot || !section}
    emptyTitle="报告章节不存在"
    emptyDescription="当前快照未包含该章节，可返回报告总览。"
    emptyAction={{ label: '返回报告总览', href: routePaths.tasks.section(taskId, 'report') }}
  >
    {snapshot && section && versionsQuery.data && selectedVersion && <div className="mo-page-shell min-w-0 py-6">
      <header className="border-t-2 border-m3-primary pt-5"><div className="flex flex-wrap items-start justify-between gap-4"><div><p className="font-mono text-xs uppercase text-m3-primary">章节 · {section.title}</p><h1 className="mt-2 text-2xl font-semibold">{section.title}</h1><p className="mt-2 text-sm text-[var(--mo-ink-muted)]">报告版本 {snapshot.version} · 主产物 {ARTIFACT_PRESENTATIONS[section.primary_artifact_type].label}</p>{!isLatestVersion && <p className="mt-2 text-sm text-m3-on-warn">历史版本仅供阅读；请切回最新版本后再定向再生成。</p>}</div><div className="flex flex-wrap items-center gap-2"><ReportVersionPicker versions={versionsQuery.data} selectedVersion={selectedVersion} onChange={(version) => setSearchParams({ version: String(version) })} /><Button type="button" onClick={() => setRegenerateOpen(true)} disabled={!isLatestVersion || regenerate.isPending}><RefreshCcw className="h-4 w-4" aria-hidden />定向再生成本节</Button></div></div></header>

      <div className="mt-6 grid gap-6 xl:grid-cols-[17rem_minmax(0,1fr)_18rem]"><aside><Link to={`${routePaths.tasks.section(taskId, 'report')}?${new URLSearchParams({ version: String(snapshot.version) })}`} className="mb-3 inline-block text-sm text-m3-on-primary-container hover:underline">返回报告总览</Link><ReportSectionNav taskId={taskId} sections={snapshot.sections} version={snapshot.version} selectedKey={sectionKey} hasMechanism={Boolean(snapshot.mechanism?.repos?.length)} hasPapers={paperChapterVisible(papersFromSnapshot(snapshot))} /></aside><article className="min-w-0"><SafeMarkdown markdown={section.markdown} />
        {evidenceIndexQuery.isLoading && <p className="mt-4 text-sm text-[var(--mo-ink-muted)]">正在加载本版证据索引。</p>}
        {evidenceIndexQuery.isError && <section className="mt-4 border-l-2 border-m3-warn-line bg-m3-warn-surface p-4"><p className="text-sm text-m3-on-warn">本版证据索引暂不可用；证据关系尚未标示。</p><button type="button" className="mt-2 text-sm text-m3-on-primary-container hover:underline" onClick={() => void evidenceIndexQuery.refetch()}>重试证据索引</button></section>}
        {section.warnings.length > 0 && <section className="mt-6 border-l-2 border-m3-warn-line bg-m3-warn-surface p-4"><h2 className="font-semibold text-m3-on-warn">本节警告</h2><ul className="mt-2 list-inside list-disc text-sm">{section.warnings.map((warning, warningIndex) => <li key={`${warningIndex}-${warning}`}>{warning}</li>)}</ul></section>}
        <section className="mt-7 border-t-2 border-m3-primary pt-5"><h2 className="text-lg font-semibold">论断</h2>{section.claims.length === 0 ? <p className="mt-2 text-sm text-m3-on-warn">本节尚无独立论断。</p> : <div className="mt-3 space-y-3">{section.claims.map((claim) => <article key={claim.id} className="border border-[var(--mo-line)] p-4"><div className="flex flex-wrap items-center gap-2"><ClaimLabel label={claim.label} />{claim.requires_user_review && <span className="text-xs text-m3-on-warn">需要用户复核</span>}</div><p className="mt-2 text-sm">{cardText(claim.claim)}</p><div className="mt-3 flex flex-wrap gap-2">{claim.evidence_ids.map((id, index) => <ReportEvidenceLink key={id} taskId={taskId} reportVersion={snapshot.version} section={section.key} evidenceId={id} claimId={claim.id} evidence={evidenceById.get(id)} ordinal={index + 1} />)}</div></article>)}</div>}</section>
      </article><aside className="border-l border-m3-info-line pl-5"><p className="text-xs font-medium text-[var(--mo-ink-muted)]">本节依据</p><h2 className="mt-2 font-semibold">证据与产物</h2>{artifactReference && <Link to={`${routePaths.tasks.section(taskId, 'artifacts')}?${new URLSearchParams({ artifact: artifactReference.artifact_type, version: String(artifactReference.version) })}`} className="mt-3 inline-flex items-center gap-1 text-sm text-m3-on-primary-container hover:underline">{ARTIFACT_PRESENTATIONS[artifactReference.artifact_type].label} · 版本 {artifactReference.version}<ExternalLink className="h-3 w-3" aria-hidden /></Link>}<div className="mt-4 flex flex-col items-start gap-2">{section.evidence_ids.length === 0 ? <span className="text-sm text-m3-on-warn">暂无证据</span> : section.evidence_ids.map((id, index) => <ReportEvidenceLink key={id} taskId={taskId} reportVersion={snapshot.version} section={section.key} evidenceId={id} evidence={evidenceById.get(id)} ordinal={index + 1} />)}</div></aside></div>

      <SectionRegenerateDialog open={regenerateOpen} sectionKey={sectionKey} sectionTitle={section.title} baseVersion={snapshot.version} pending={regenerate.isPending} onOpenChange={setRegenerateOpen} onRegenerate={regenerateSection} />
    </div>}
  </QueryState>
}
