import { ExternalLink } from 'lucide-react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { useRepoCards } from '@/api/repos'
import { QueryState } from '@/components/common/QueryState'
import { ClaimLabel } from '@/components/common/ClaimLabel'
import { SupportingDrawer } from '@/components/common/SupportingDrawer'
import type { ClaimLabel as ClaimLabelType } from '@/types'

interface RepoDetailDrawerProps {
  taskId: string
  repoId: string | null
  open: boolean
  onClose: () => void
}

function evidencePath(taskId: string, evidenceId: string): string {
  return `${routePaths.tasks.section(taskId, 'evidence')}?${new URLSearchParams({ evidence: evidenceId }).toString()}`
}

function ValueList({ values }: { values: string[] }) {
  if (values.length === 0) return <p className="text-sm text-m3-on-warn">待补充</p>
  return <ul className="mt-2 list-inside list-disc space-y-1 text-sm">{values.map((value) => <li key={value} className="break-all">{value}</li>)}</ul>
}

function RepoField({ title, label, children }: { title: string; label?: ClaimLabelType; children: React.ReactNode }) {
  return (
    <section className="border-t border-[var(--mo-line)] pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">{title}</h3>
        {label && <ClaimLabel label={label} />}
      </div>
      <div className="mt-2">{children}</div>
    </section>
  )
}

export function RepoDetailDrawer({ taskId, repoId, open, onClose }: RepoDetailDrawerProps) {
  const repoQuery = useRepoCards(taskId, open)
  const repo = repoQuery.data?.find((candidate) => candidate.id === repoId)

  return (
    <SupportingDrawer
      open={open}
      onClose={onClose}
      title={repo?.repo_name ?? '仓库详情'}
      technical
      width="lg"
    >
      <QueryState
        isLoading={repoQuery.isLoading}
        isError={repoQuery.isError}
        error={repoQuery.error}
        onRetry={() => void repoQuery.refetch()}
        isEmpty={!repo}
        emptyTitle="未找到仓库分析"
        emptyDescription="该实体尚未与 RepoCard 对齐，关系已保留，可等待工作流补全。"
      >
        {repo && (
          <div className="space-y-4">
            <div>
              <a href={repo.repo_url} target="_blank" rel="noreferrer" className="inline-flex max-w-full items-center gap-1 text-sm text-m3-on-primary-container hover:underline">
                <span className="truncate">{repo.repo_url}</span><ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden />
              </a>
              <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
                <div><p className="text-xs text-[var(--mo-ink-muted)]">主要语言</p><p>{repo.primary_language ?? '待补充'}</p></div>
                <div><p className="text-xs text-[var(--mo-ink-muted)]">项目类型</p><p>{repo.project_type ?? '待补充'}</p></div>
                <div><p className="text-xs text-[var(--mo-ink-muted)]">许可证</p><p>{repo.license ?? '待补充'}</p></div>
              </div>
            </div>
            <RepoField title="摘要" label={repo.field_labels.summary}><p className="text-sm">{repo.summary || '待补充'}</p></RepoField>
            <RepoField title="关键依赖" label={repo.field_labels.dependencies}><ValueList values={repo.dependencies} /></RepoField>
            <RepoField title="入口文件" label={repo.field_labels.entrypoints}><ValueList values={repo.entrypoints} /></RepoField>
            <RepoField title="测试与示例" label={repo.field_labels.test_commands ?? repo.field_labels.docs_paths}>
              <ValueList values={[...repo.test_commands, ...repo.docs_paths]} />
            </RepoField>
            <RepoField title="风险" label={repo.field_labels.risks}><ValueList values={repo.risks} /></RepoField>
            <RepoField title="证据链">
              {repo.evidence_ids.length === 0 ? <p className="text-sm text-m3-on-warn">待补充</p> : (
                <div className="flex flex-wrap gap-2">
                  {repo.evidence_ids.map((id) => (
                    <Link key={id} to={evidencePath(taskId, id)} className="inline-flex items-center gap-1 border border-m3-info-line bg-m3-primary-selected px-2 py-1 font-mono text-xs text-m3-on-primary-container">
                      {id}<ExternalLink className="h-3 w-3" aria-hidden />
                    </Link>
                  ))}
                </div>
              )}
            </RepoField>
          </div>
        )}
      </QueryState>
    </SupportingDrawer>
  )
}
