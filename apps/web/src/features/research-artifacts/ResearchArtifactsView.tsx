import { cardText } from '@/lib/cardText'
import { useMemo, useState } from 'react'
import { GitBranchPlus, RefreshCcw } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import {
  useArtifact,
  useArtifactIndex,
  useArtifactVersions,
  useRegenerateArtifact,
} from '@/api/artifacts'
import { ClaimLabel } from '@/components/common/ClaimLabel'
import { QueryState } from '@/components/common/QueryState'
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

function evidencePath(taskId: string, evidenceId: string): string {
  return `${routePaths.tasks.section(taskId, 'evidence')}?${new URLSearchParams({ evidence: evidenceId }).toString()}`
}

export function ResearchArtifactsView({ taskId }: { taskId: string }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const [regenerateOpen, setRegenerateOpen] = useState(false)
  const [repoId, setRepoId] = useState<string | null>(null)
  const indexQuery = useArtifactIndex(taskId)
  const requestedType = searchParams.get('artifact')
  const selectedType: ArtifactType = isArtifactType(requestedType)
    ? requestedType
    : indexQuery.data?.[0]?.artifact_type ?? 'research_brief'
  const requestedVersion = parseVersion(searchParams.get('version'))
  const artifactQuery = useArtifact(taskId, selectedType, requestedVersion)
  const versionsQuery = useArtifactVersions(taskId, selectedType)
  const regenerate = useRegenerateArtifact()
  const artifact = artifactQuery.data
  const presentation = ARTIFACT_PRESENTATIONS[selectedType]
  const summary = indexQuery.data?.find((item) => item.artifact_type === selectedType)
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
    setSearchParams({ artifact: artifactType })
  }

  const selectVersion = (version: number) => {
    setSearchParams({ artifact: selectedType, version: String(version) })
  }

  const submitRegeneration = async (payload: RegenerateArtifactRequest) => {
    if (!isLatestVersion) return
    try {
      const result = await regenerate.mutateAsync({ taskId, artifactType: selectedType, payload })
      setRegenerateOpen(false)
      setSearchParams({ artifact: selectedType, version: String(result.artifact.version) })
      toast.success(`已创建${presentation.label}版本 ${result.artifact.version}`)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '定向再生成失败')
      throw error
    }
  }

  return (
    <QueryState
      isLoading={indexQuery.isLoading}
      isError={indexQuery.isError}
      error={indexQuery.error}
      onRetry={() => void indexQuery.refetch()}
      isEmpty={!indexQuery.data || indexQuery.data.length === 0}
      emptyTitle="尚无研究产物"
      emptyDescription="工作流完成相应节点后，六类版本化研究产物会在此出现。"
      emptyAction={{ label: '查看工作流', href: routePaths.tasks.section(taskId, 'workflow') }}
    >
      {indexQuery.data && indexQuery.data.length > 0 && (
        <div className="mo-page-shell mo-artifact-workspace min-w-0 py-6">
          <header className="mo-workbench-header" data-atlas-code="A-03">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <p className="mo-workbench-kicker font-mono text-xs uppercase">研究产物索引</p>
                <h1 className="mt-2 text-2xl font-semibold">研究产物</h1>
                <p className="mt-2 max-w-3xl text-sm text-[var(--mo-ink-muted)]">
                  版本、来源、证据覆盖、矛盾与待补充项均保持可见。定向再生成始终创建新版本。
                </p>
              </div>
              <Button type="button" onClick={() => setRegenerateOpen(true)} disabled={!artifact || !isLatestVersion || regenerate.isPending}>
                <RefreshCcw className="h-4 w-4" aria-hidden />定向再生成
              </Button>
            </div>
          </header>

          <div className="mo-artifact-frame mt-6 grid gap-6 xl:grid-cols-[17rem_minmax(0,1fr)_17rem]">
            <aside>
              <ArtifactTypeNav summaries={indexQuery.data} selectedType={selectedType} onSelect={selectType} />
            </aside>

            <QueryState
              isLoading={artifactQuery.isLoading}
              isError={artifactQuery.isError}
              error={artifactQuery.error}
              onRetry={() => void artifactQuery.refetch()}
              isEmpty={!artifact}
              emptyTitle="产物版本不可用"
              emptyDescription="当前类型或版本尚未生成，可切换其他索引项。"
            >
              {artifact && (
                <article className="min-w-0">
                  <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[var(--mo-line)] pb-4">
                    <div>
                      <p className="font-mono text-xs uppercase text-blue-700">{presentation.code} · 版本 {artifact.version}</p>
                      <h2 className="mt-2 text-xl font-semibold">{presentation.label}</h2>
                      <p className="mt-1 text-sm text-[var(--mo-ink-muted)]">{presentation.description}</p>
                      {!isLatestVersion && <p className="mt-2 text-sm text-amber-800">历史版本仅供阅读；请切回最新版本后再定向再生成。</p>}
                    </div>
                    <ArtifactVersionPicker versions={versions} selectedVersion={artifact.version} onChange={selectVersion} />
                  </div>

                  <div className="mt-4 flex flex-wrap gap-2">
                    <MetricChip label="本产物证据引用" value={artifact.evidence_ids.length} tone="blue" />
                    <MetricChip label="本产物论断" value={artifact.claims.length} tone="slate" />
                    <MetricChip label="缺失证据" value={summary?.evidence_coverage.missing_count ?? 0} tone={(summary?.evidence_coverage.missing_count ?? 0) > 0 ? 'red' : 'green'} />
                    <MetricChip label="阻断项" value={summary?.blocker_count ?? 0} tone={(summary?.blocker_count ?? 0) > 0 ? 'amber' : 'green'} />
                  </div>

                  <div className="mt-6"><ArtifactPayloadView taskId={taskId} artifact={artifact} onOpenRepository={setRepoId} /></div>

                  <section className="mt-8 border-t-2 border-blue-700 pt-5" aria-labelledby="artifact-claims-title">
                    <div className="flex items-center gap-2"><GitBranchPlus className="h-4 w-4 text-blue-700" aria-hidden /><h2 id="artifact-claims-title" className="text-base font-semibold">论断与证据</h2></div>
                    {artifact.claims.length === 0 ? <p className="mt-3 text-sm text-amber-800">尚无独立论断。</p> : (
                      <div className="mt-3 space-y-3">
                        {artifact.claims.map((claim) => (
                          <article key={claim.id} className="border border-[var(--mo-line)] p-4">
                            <div className="flex flex-wrap items-center gap-2"><ClaimLabel label={claim.label} />{claim.requires_user_review && <span className="text-xs text-amber-800">需要用户复核</span>}<span className="ml-auto text-xs text-[var(--mo-ink-muted)]">信心度 {Math.round(claim.confidence * 100)}%</span></div>
                            <p className="mt-3 text-sm">{cardText(claim.claim)}</p>
                            <div className="mt-3 flex flex-wrap gap-2">
                              {claim.evidence_ids.length === 0 ? <span className="text-xs text-amber-800">暂无证据</span> : claim.evidence_ids.map((id) => <Link key={id} to={evidencePath(taskId, id)} className="border border-blue-200 bg-blue-50 px-2 py-1 font-mono text-xs text-blue-800">{id}</Link>)}
                            </div>
                          </article>
                        ))}
                      </div>
                    )}
                  </section>
                </article>
              )}
            </QueryState>

            {artifact ? <ArtifactProvenance artifact={artifact} /> : <aside />}
          </div>

          {artifact && <ArtifactRegenerateDialog open={regenerateOpen} artifactType={selectedType} baseVersion={artifact.version} pending={regenerate.isPending} onOpenChange={setRegenerateOpen} onRegenerate={submitRegeneration} />}
          <RepoDetailDrawer taskId={taskId} repoId={repoId} open={repoId !== null} onClose={() => setRepoId(null)} />
        </div>
      )}
    </QueryState>
  )
}
