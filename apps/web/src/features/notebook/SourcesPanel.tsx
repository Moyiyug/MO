import { Check as CheckIcon, ChevronDown, ChevronRight, Compass, FileCode2, MoreHorizontal, PanelLeftClose, Plus, Trash2 } from 'lucide-react'
import { useRef, useState } from 'react'

import { useDeleteSource, useRepoTree, useUpdateSource } from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { QueryState } from '@/components/common/QueryState'
import { Check } from '@/components/ui/check'
import { Skeleton } from '@/components/ui/loading'
import { Menu } from '@/components/ui/menu'
import { useAgentUiStore } from '@/stores/agentUiStore'
import type { NotebookSource, RepoTreeNode } from '@/types/notebook'

import { SOURCE_KIND_LABEL, paperLine, taskStatusLabel } from './notebookText'
import { groupNodes } from './repoTree'
import { SourceKindIcon } from './sourceIcons'
import { SourceReader, type SourceReaderProps } from './SourceReader'
import type { ChunkIndex } from './useChunkIndex'

export interface SourcesPanelProps {
  notebookId: string
  sources: NotebookSource[]
  loading?: boolean
  failed?: boolean
  hasData?: boolean
  onRetry?: () => void
  chunks: ChunkIndex
  onAsk: (question: string) => void
  onCollapse?: () => void
  returnToOrigin?: SourceReaderProps['returnToOrigin']
}

function originLabel(source: NotebookSource): string {
  if (source.kind === 'repo') return source.origin === 'github' ? 'GitHub 仓库' : '代码仓库 · 复用 MO 分析'
  if (source.kind === 'task') return `研究任务 · ${taskStatusLabel(source.task_status)}`
  if (source.kind === 'paper') {
    const details = paperLine(source)
    return details === '论文' ? details : `论文 · ${details}`
  }
  return SOURCE_KIND_LABEL[source.kind] ?? '来源'
}

function shortTitle(source: NotebookSource): string {
  return source.title.replace(/\s+/g, ' ').trim()
}

type SourceFilter = 'all' | 'code' | 'paper' | 'task' | 'web' | 'doc'

const SOURCE_FILTERS: Array<{ id: Exclude<SourceFilter, 'all'>; label: string }> = [
  { id: 'code', label: '代码' },
  { id: 'paper', label: '论文' },
  { id: 'task', label: '研究任务' },
  { id: 'web', label: '网页' },
  { id: 'doc', label: '文档' },
]

function sourceFilterOf(source: NotebookSource): Exclude<SourceFilter, 'all'> {
  if (source.kind === 'repo') return 'code'
  if (source.kind === 'paper') return 'paper'
  if (source.kind === 'task') return 'task'
  if (source.kind === 'url') return 'web'
  return 'doc'
}

export function SourcesPanel({ notebookId, sources, loading, failed, hasData, onRetry, chunks, onAsk, onCollapse, returnToOrigin }: SourcesPanelProps) {
  const preview = useAgentUiStore((state) => state.sourcePreview)
  const openAddSource = useAgentUiStore((state) => state.openAddSource)
  const openDiscover = useAgentUiStore((state) => state.openDiscover)
  const updateSource = useUpdateSource()
  const deleteSource = useDeleteSource()
  const sourceWriteLock = useRef(false)
  const [sourceWritePending, setSourceWritePending] = useState(false)
  const [failedChoices, setFailedChoices] = useState<string[]>([])
  const [failedDelete, setFailedDelete] = useState<string | null>(null)
  async function updateChoices(items: NotebookSource[], enabled: boolean) {
    if (sourceWriteLock.current || items.length === 0) return
    sourceWriteLock.current = true
    setSourceWritePending(true)
    setFailedChoices([])
    try {
      const results = await Promise.allSettled(items.map((source) => updateSource.mutateAsync({ notebookId, sourceId: source.id, enabled })))
      setFailedChoices(items.filter((_, index) => results[index].status === 'rejected').map((item) => item.title))
      onRetry?.()
    } finally {
      sourceWriteLock.current = false
      setSourceWritePending(false)
    }
  }
  async function removeSource(source: NotebookSource) {
    if (sourceWriteLock.current) return
    sourceWriteLock.current = true
    setSourceWritePending(true)
    setFailedDelete(null)
    try {
      await deleteSource.mutateAsync({ notebookId, sourceId: source.id })
    } catch {
      setFailedDelete(source.title)
    } finally {
      sourceWriteLock.current = false
      setSourceWritePending(false)
    }
  }
  const enabledCount = sources.filter((source) => source.enabled).length
  const allOn = sources.length > 0 && enabledCount === sources.length
  const [filter, setFilter] = useState<SourceFilter>('all')
  const filterCounts = sources.reduce<Record<string, number>>((acc, source) => {
    const key = sourceFilterOf(source)
    acc[key] = (acc[key] ?? 0) + 1
    return acc
  }, {})
  const visibleFilters = SOURCE_FILTERS.filter((item) => filterCounts[item.id])
  const activeFilter = filter !== 'all' && filterCounts[filter] ? filter : 'all'
  const shown = activeFilter === 'all' ? sources : sources.filter((source) => sourceFilterOf(source) === activeFilter)

  if (preview && preview.notebookId === notebookId) {
    return <SourceReader notebookId={notebookId} target={preview} chunks={chunks} onAsk={onAsk} returnToOrigin={returnToOrigin} />
  }

  return (
    <section aria-label="来源" className="mo-nb-col mo-nb-sources">
      <header className="mo-nb-col-head">
        <h2>来源</h2>
        {onCollapse ? (
          <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon ml-auto" aria-label="收起来源栏" data-tip="收起" data-tip-side="bottom" onClick={onCollapse}>
            <PanelLeftClose aria-hidden="true" />
          </button>
        ) : null}
      </header>
      <div className="mo-nb-sources-top m3-src-actions">
        <button type="button" className="m3-btn m3-btn--filled" onClick={() => openAddSource(notebookId, 'menu')}>
          <Plus aria-hidden="true" />
          添加来源
        </button>
        <button
          type="button"
          className="m3-btn m3-btn--outlined"
          title="按学习目标推荐论文和代码仓库，勾选后批量加入"
          onClick={() => openDiscover(notebookId)}
        >
          <Compass aria-hidden="true" />
          发现来源
        </button>
      </div>
      {visibleFilters.length > 1 ? (
        <div className="m3-src-filters" role="group" aria-label="按类型筛选来源">
          <button type="button" className="m3-chip" aria-pressed={activeFilter === 'all'} onClick={() => setFilter('all')}>
            {activeFilter === 'all' ? <CheckIcon aria-hidden="true" /> : null}全部
          </button>
          {visibleFilters.map((item) => (
            <button key={item.id} type="button" className="m3-chip" aria-pressed={activeFilter === item.id} onClick={() => setFilter(item.id)}>
              {activeFilter === item.id ? <CheckIcon aria-hidden="true" /> : null}{item.label} {filterCounts[item.id]}
            </button>
          ))}
        </div>
      ) : null}
      {sources.length > 0 ? (
        <label className="mo-nb-selectall">
          <span>已选 <b key={enabledCount} className="mo-count-roll">{enabledCount}</b>/{sources.length}</span>
          <Check
            checked={allOn}
            aria-label="全选来源"
            disabled={sourceWritePending}
            onChange={() => void updateChoices(sources.filter((source) => source.enabled === allOn), !allOn)}
          />
        </label>
      ) : null}
      <div className="mo-nb-col-body">
        {sourceWritePending ? <ActionFeedback state="pending" title="正在更新来源" /> : null}
        {failedChoices.length > 0 ? <ActionFeedback state="submit-error" title="选择未能保存"
          description={<span className="[overflow-wrap:anywhere]">请检查勾选状态后重试（{failedChoices.join('、')}）。</span>} /> : null}
        {failedDelete ? <ActionFeedback state="submit-error" title="未能删除来源"
          description={<span className="[overflow-wrap:anywhere]">请重试移除「{failedDelete}」。</span>} /> : null}
        <QueryState isLoading={loading} isError={failed} hasData={hasData} onRetry={onRetry}
          isEmpty={!failed && sources.length === 0} emptyTitle="还没有来源"
          emptyDescription="添加已有材料，或按学习目标发现论文和代码仓库。"
          loadingSkeleton={<Skeleton shape="rows" className="px-1 py-2" />}>
          <ul className="mo-nb-source-list" aria-label="来源列表">
            {shown.map((source) => <SourceRow key={source.id} notebookId={notebookId} source={source}
              writePending={sourceWritePending}
              onChange={(enabled) => void updateChoices([source], enabled)}
              onRemove={() => void removeSource(source)} />)}
          </ul>
        </QueryState>
      </div>
    </section>
  )
}

function SourceRow({ notebookId, source, writePending, onChange, onRemove }: {
  notebookId: string
  source: NotebookSource
  writePending: boolean
  onChange: (enabled: boolean) => void
  onRemove: () => void
}) {
  const [expanded, setExpanded] = useState(false)
  const openSourcePreview = useAgentUiStore((state) => state.openSourcePreview)
  const isRepo = source.kind === 'repo'
  const failed = source.status === 'failed'
  return (
    <li className={`mo-nb-source ${source.enabled ? '' : 'is-off'} ${expanded ? 'is-expanded' : ''}`}>
      <div className="mo-nb-source-row">
        <span className={`mo-nb-source-icon kind-${source.kind}`}><SourceKindIcon kind={source.kind} /></span>
        <button
          type="button"
          className="mo-nb-source-main"
          onClick={() => openSourcePreview({ notebookId, sourceId: source.id })}
          title={source.title}
        >
          <span className="mo-nb-source-title">{shortTitle(source)}</span>
          <span className="mo-nb-source-sub">
            {originLabel(source)}{failed ? ' · 导入失败' : ''}
          </span>
        </button>
        <Menu
          label={`来源 ${source.title} 的操作`}
          className="mo-nb-source-menu"
          items={[
            {
              key: 'delete',
              label: '删除来源',
              icon: <Trash2 aria-hidden="true" />,
              danger: true,
              disabled: writePending,
              confirm: { text: `从笔记本移除「${shortTitle(source)}」？`, confirmLabel: '删除' },
              onSelect: onRemove,
            },
          ]}
          trigger={(props) => (
            <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label={`更多操作 ${source.title}`} {...props}>
              <MoreHorizontal aria-hidden="true" />
            </button>
          )}
        />
        <Check
          checked={source.enabled}
          disabled={writePending}
          aria-label={`在对话中使用 ${source.title}`}
          onChange={(event) => onChange(event.target.checked)}
        />
      </div>
      {isRepo && !failed ? <RepoSummary notebookId={notebookId} source={source} expanded={expanded} onToggle={() => setExpanded((value) => !value)} /> : null}
      {isRepo && expanded ? <RepoFiles notebookId={notebookId} source={source} /> : null}
    </li>
  )
}

/** One quiet line under a repo: 概览 · 代码 7 · 文档 1 · 展开 (AUDIT B1). */
function RepoSummary({ notebookId, source, expanded, onToggle }: { notebookId: string; source: NotebookSource; expanded: boolean; onToggle: () => void }) {
  const tree = useRepoTree(notebookId, source.id)
  const counts = new Map<string, number>()
  for (const node of tree.data?.nodes ?? []) {
    const kind = node.group.split(/\s*·\s*/)[0]
    counts.set(kind, (counts.get(kind) ?? 0) + (node.kind === 'file' ? 1 : 0))
  }
  const parts = [...counts.entries()].map(([kind, count]) => (count ? `${kind} ${count}` : kind))
  const off = (tree.data?.nodes ?? []).filter((node) => !node.enabled).length
  return (
    <button type="button" className="mo-nb-repo-sum" aria-expanded={expanded} aria-label={expanded ? '收起仓库结构' : '展开仓库结构'} onClick={onToggle}>
      <span className="truncate">{tree.isLoading ? '正在读取结构…' : parts.join(' · ') || originLabel(source)}{off ? ` · 已排除 ${off}` : ''}</span>
      <span className="mo-nb-repo-toggle">{expanded ? '收起' : '展开'}{expanded ? <ChevronDown aria-hidden="true" /> : <ChevronRight aria-hidden="true" />}</span>
    </button>
  )
}

/** Expanded repo: icon + name only. Fine-grained selection lives in the source reader (RepoTreeView). */
function RepoFiles({ notebookId, source }: { notebookId: string; source: NotebookSource }) {
  const tree = useRepoTree(notebookId, source.id)
  const openSourcePreview = useAgentUiStore((state) => state.openSourcePreview)
  const [showAll, setShowAll] = useState(false)
  if (!tree.data) return null
  const groups = groupNodes(tree.data.nodes).reduce<{ list: [string, RepoTreeNode[]][]; used: number }>((acc, [group, nodes]) => {
    const visible = showAll ? nodes : nodes.slice(0, Math.max(0, 8 - acc.used))
    return { list: [...acc.list, [group, visible]], used: acc.used + visible.length }
  }, { list: [], used: 0 }).list
  return (
    <div className="mo-nb-files" aria-label={`${source.title} 结构`}>
      {groups.map(([group, visible]) => {
        if (!visible.length) return null
        return (
          <div key={group} className="mo-nb-files-group">
            <p>{group}</p>
            <ul>
              {visible.map((node) => (
                <li key={node.key} className={node.enabled ? '' : 'is-off'}>
                  <button
                    type="button"
                    title={node.role ?? node.label}
                    onClick={() => openSourcePreview({ notebookId, sourceId: source.id, highlightRef: node.refs[0] ?? null })}
                  >
                    <FileCode2 aria-hidden="true" />
                    <span className="truncate">{node.kind === 'file' ? node.label.split('/').pop() : node.label}</span>
                    {node.is_entry ? <span className="ui-tag ui-tag--brand">入口</span> : null}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )
      })}
      {!showAll && tree.data.nodes.length > 8 ? (
        <button type="button" className="mo-nb-files-more" onClick={() => setShowAll(true)}>显示全部 {tree.data.nodes.length} 项</button>
      ) : null}
    </div>
  )
}
