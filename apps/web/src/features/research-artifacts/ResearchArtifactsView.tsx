import { cardText } from '@/lib/cardText'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { GitBranchPlus, RefreshCcw } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { BasisNavigation } from '@/features/basis/BasisNavigation'
import {
  useArtifact,
  useArtifactIndex,
  useArtifactVersions,
  useRegenerateArtifact,
  artifactKeys,
  fetchArtifact,
} from '@/api/artifacts'
import { ClaimLabel } from '@/components/common/ClaimLabel'
import { QueryState } from '@/components/common/QueryState'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { regenerationDraftKey, useRegenerationUiStore } from '@/stores/regenerationUiStore'
import { MetricChip } from '@/components/common/visual'
import { Button } from '@/components/ui/button'
import { RepoDetailDrawer } from '@/features/tasks/components/RepoDetailDrawer'
import { ARTIFACT_TYPES, type ArtifactType, type RegenerateArtifactRequest } from '@/types'

import { ARTIFACT_PRESENTATIONS } from './artifactPresentation'
import { ArtifactPayloadView } from './components/ArtifactPayloadView'
import { ArtifactProvenance } from './components/ArtifactProvenance'
import { ArtifactRegenerateDialog } from './components/ArtifactRegenerateDialog'
import { ArtifactTypeNav } from './components/ArtifactTypeNav'
import { ArtifactVersionPicker } from './components/ArtifactVersionPicker'

function isArtifactType(value: string | null): value is ArtifactType {
  return ARTIFACT_TYPES.some((type) => type === value)
}

function parseVersion(value: string | null): number | undefined {
  if (!value) return undefined
  const parsed = Number(value)
  return Number.isInteger(parsed) && parsed > 0 ? parsed : undefined
}

function evidencePath(taskId: string, evidenceId: string, context: URLSearchParams): string {
  const params = new URLSearchParams(context)
  params.delete('tab')
  params.set('evidence', evidenceId)
  return `${routePaths.tasks.section(taskId, 'evidence')}?${params}`
}

export function ResearchArtifactsView({ taskId, embedded = false, active = true }: { taskId: string; embedded?: boolean; active?: boolean }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const queryClient = useQueryClient()
  const [regenerateOpen, setRegenerateOpen] = useState(false)
  const foreground = useRef(false)
  useEffect(() => { foreground.current = active && regenerateOpen; return () => { foreground.current = false } }, [active, regenerateOpen])
  const [regenerationTarget, setRegenerationTarget] = useState<{ type: ArtifactType; version: number } | null>(null)
  const [repoId, setRepoId] = useState<string | null>(null)
  const indexQuery = useArtifactIndex(taskId)
  const requestedType = searchParams.get('artifact')
  const selectedType: ArtifactType = isArtifactType(requestedType)
    ? requestedType
    : indexQuery.data?.[0]?.artifact_type ?? 'research_brief'
  const retainedDraft = useRegenerationUiStore((state) => state.drafts[regenerationDraftKey(taskId, 'artifact', selectedType)])
  const requestedVersion = parseVersion(searchParams.get('version'))
  const artifactQuery = useArtifact(taskId, selectedType, requestedVersion)
  const versionsQuery = useArtifactVersions(taskId, selectedType)
  const regenerate = useRegenerateArtifact()
  const artifact = artifactQuery.data
  const presentation = ARTIFACT_PRESENTATIONS[selectedType]
  const summary = indexQuery.data?.find((item) => item.artifact_type === selectedType)
  const versionSummary = versionsQuery.data?.find((item) => item.version === artifact?.version) ?? (summary?.version === artifact?.version ? summary : undefined)
  const isLatestVersion = Boolean(artifact && summary?.version === artifact.version)
  const versions = useMemo(() => {
    const values = [
      ...(summary?.available_versions ?? []),
      ...(versionsQuery.data?.map((item) => item.version) ?? []),
      ...(artifact ? [artifact.version] : []),
    ]
    return [...new Set(values)]
  }, [artifact, summary, versionsQuery.data])

  const selectType = (artifactType: ArtifactType) => {
    setSearchParams((prev) => { const next = new URLSearchParams(prev); next.set('artifact', artifactType); next.delete('version'); return next })
  }

  const selectVersion = (version: number) => {
    setSearchParams((prev) => { const next = new URLSearchParams(prev); next.set('artifact', selectedType); next.set('version', String(version)); return next })
  }

  const submitRegeneration = async (payload: RegenerateArtifactRequest) => {
    if (!regenerationTarget) throw new Error('No selected regeneration target')
    return regenerate.mutateAsync({ taskId, artifactType: regenerationTarget.type, payload })
  }

  const showRegenerationResult = (result: import('@/types').RegenerationResult) => {
    if (!foreground.current) return false
    setRegenerateOpen(false)
    setRegenerationTarget(null)
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev)
      next.set('artifact', result.artifact.artifact_type)
      next.set('version', String(result.artifact.version))
      if (next.has('reportVersion')) next.set('reportVersion', String(result.snapshot.version))
      return next
    })
    toast.success(`已创建${ARTIFACT_PRESENTATIONS[result.artifact.artifact_type].label}版本 ${result.artifact.version}`)
    return true
  }

  return (
    <>
    {!embedded && <BasisNavigation taskId={taskId} active="artifacts" />}
    <QueryState
      isLoading={indexQuery.isLoading}
      isError={indexQuery.isError}
      error={indexQuery.error}
      hasData={Boolean(indexQuery.data)}
      onRetry={() => void indexQuery.refetch()}
      isEmpty={!indexQuery.data || indexQuery.data.length === 0}
      emptyTitle="尚无研究产物"
      emptyDescription="工作流完成相应节点后，六类版本化研究产物会在此出现。"
      emptyAction={{ label: '查看工作流', href: routePaths.tasks.section(taskId, 'workflow') }}
    >
      {indexQuery.data && indexQuery.data.length > 0 && (
        <div className="mo-artifact-workspace m3-art min-w-0">
          <header className="mo-workbench-header m3-art-head" data-atlas-code="A-03">
            <div className="m3-art-head-row">
              <h1 className="m3-art-title">研究产物</h1>
              <Button type="button" variant="tint" onClick={() => { if (artifact || retainedDraft) setRegenerationTarget({ type: selectedType, version: retainedDraft?.baseVersion ?? artifact!.version }); setRegenerateOpen(true) }} disabled={!retainedDraft && (!artifact || !isLatestVersion || regenerate.isPending)}>
                <RefreshCcw className="h-4 w-4" aria-hidden />{retainedDraft ? '继续本次再生成' : '定向再生成'}
              </Button>
            </div>
            <p className="m3-art-lead">阅读研究产物，核对证据与版本。</p>
          </header>
          {!regenerateOpen && retainedDraft && (retainedDraft.pending || retainedDraft.issue || retainedDraft.resultKey) && <ActionFeedback state={retainedDraft.pending ? 'pending' : retainedDraft.resultKey ? 'success' : retainedDraft.issue!.state} description={retainedDraft.resultKey ? '离开期间已收到新版本，继续本次再生成可查看结果。' : retainedDraft.issue?.description ?? '本次操作仍在进行，返回后继续核对；不会自动开始新一轮。'} />}

          <div className="m3-art-frame">
            <aside className="m3-art-nav">
              <ArtifactTypeNav summaries={indexQuery.data} selectedType={selectedType} onSelect={selectType} />
            </aside>

            <QueryState
              isLoading={artifactQuery.isLoading}
              isError={artifactQuery.isError}
              error={artifactQuery.error}
              hasData={Boolean(artifactQuery.data)}
              onRetry={() => void artifactQuery.refetch()}
              isEmpty={!artifact}
              emptyTitle="产物版本不可用"
              emptyDescription="当前类型或版本尚未生成，可切换其他索引项。"
            >
              {artifact && (
                <article className="m3-panel m3-art-doc min-w-0">
                  <div className="m3-art-doc-head">
                    <div>
                      <p className="m3-art-code">{isLatestVersion ? '当前版本' : '历史版本'} · 版本 {artifact.version}</p>
                      <h2 className="m3-art-doc-title">{presentation.label}</h2>
                      <p className="mt-1 text-sm text-[var(--m3-on-surface-variant)]">{presentation.description}</p>
                      {!isLatestVersion && <p className="mt-2 text-sm text-m3-on-warn">历史版本仅供阅读；请切回最新版本后再定向再生成。</p>}
                    </div>
                    <ArtifactVersionPicker versions={versions} selectedVersion={artifact.version} onChange={selectVersion} />
                  </div>

                  <div className="mt-4 flex flex-wrap gap-2">
                    <MetricChip label="本产物证据引用" value={artifact.evidence_ids.length} tone="blue" />
                    <MetricChip label="本产物论断" value={artifact.claims.length} tone="slate" />
                    {versionSummary && <><MetricChip label="缺失证据" value={versionSummary.evidence_coverage.missing_count} tone={versionSummary.evidence_coverage.missing_count > 0 ? 'red' : 'slate'} />
                    <MetricChip label="阻断项" value={versionSummary.blocker_count} tone={versionSummary.blocker_count > 0 ? 'amber' : 'slate'} /></>}
                  </div>

                  <div className="mt-6 m3-art-reading"><ArtifactPayloadView taskId={taskId} artifact={artifact} onOpenRepository={setRepoId} /></div>

                  <section className="m3-art-claims" aria-labelledby="artifact-claims-title">
                    <div className="flex items-center gap-2"><GitBranchPlus className="h-4 w-4 text-[var(--m3-primary)]" aria-hidden /><h2 id="artifact-claims-title" className="text-base font-semibold">论断与证据</h2></div>
                    {artifact.claims.length === 0 ? <p className="mt-3 text-sm text-m3-on-warn">尚无独立论断。</p> : (
                      <div className="mt-3 space-y-3">
                        {artifact.claims.map((claim) => (
                          <article key={claim.id} className="m3-art-claim">
                            <div className="flex flex-wrap items-center gap-2"><ClaimLabel label={claim.label} />{claim.requires_user_review && <span className="text-xs text-m3-on-warn">需要用户复核</span>}<span className="ml-auto text-xs text-[var(--m3-on-surface-variant)]">信心度 {Math.round(claim.confidence * 100)}%</span></div>
                            <p className="mt-3 text-sm">{cardText(claim.claim)}</p>
                            <div className="mt-3 flex flex-wrap gap-2">
                              {claim.evidence_ids.length === 0 ? <span className="text-xs text-m3-on-warn">暂无证据</span> : claim.evidence_ids.map((id) => <Link key={id} to={evidencePath(taskId, id, searchParams)} className="m3-badge m3-badge--run">{id}</Link>)}
                            </div>
                          </article>
                        ))}
                      </div>
                    )}
                  </section>
                  <ArtifactProvenance artifact={artifact} />
                </article>
              )}
            </QueryState>

          </div>

          {regenerationTarget && <ArtifactRegenerateDialog key={`${taskId}:${regenerationTarget.type}`} taskId={taskId} open={regenerateOpen && active} artifactType={regenerationTarget.type} baseVersion={regenerationTarget.version} onOpenChange={setRegenerateOpen} onRegenerate={submitRegeneration} onComplete={showRegenerationResult} onDiscard={() => { setRegenerateOpen(false); setRegenerationTarget(null) }} onReloadBase={async () => {
            const latest = await queryClient.fetchQuery({ queryKey: artifactKeys.detail(taskId, regenerationTarget.type), queryFn: () => fetchArtifact(taskId, regenerationTarget.type), staleTime: 0 })
            return latest.version
          }} />}
          <RepoDetailDrawer taskId={taskId} repoId={repoId} open={active && repoId !== null} onClose={() => setRepoId(null)} />
        </div>
      )}
    </QueryState>
    </>
  )
}
