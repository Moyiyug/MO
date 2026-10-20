import { ChevronDown, ChevronRight, FolderGit2, PanelLeftClose, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'

import { useDeleteSource, useRepoTree, useUpdateRepoTree, useUpdateSource } from '@/api/notebooks'
import { Button } from '@/components/ui/button'
import { useAgentUiStore } from '@/stores/agentUiStore'
import type { NotebookSource, RepoTreeNode } from '@/types/notebook'

import { SOURCE_KIND_LABEL, taskStatusLabel } from './notebookText'
import { SourceKindIcon } from './sourceIcons'
import { SourceReader } from './SourceReader'
import type { ChunkIndex } from './useChunkIndex'

export interface SourcesPanelProps {
  notebookId: string
  sources: NotebookSource[]
  loading?: boolean
  chunks: ChunkIndex
  onAsk: (question: string) => void
  onCollapse?: () => void
}

function originLabel(source: NotebookSource): string {
  if (source.kind === 'repo') return source.origin === 'github' ? '代码仓库 · GitHub 读取' : '代码仓库 · 复用 MO 分析'
  if (source.kind === 'task') return `研究任务 · ${taskStatusLabel(source.task_status)}`
  return SOURCE_KIND_LABEL[source.kind] ?? '来源'
}

export function SourcesPanel({ notebookId, sources, loading, chunks, onAsk, onCollapse }: SourcesPanelProps) {
  const preview = useAgentUiStore((state) => state.sourcePreview)
  const openAddSource = useAgentUiStore((state) => state.openAddSource)
  const updateSource = useUpdateSource()
  const enabledCount = sources.filter((source) => source.enabled).length
  const allOn = sources.length > 0 && enabledCount === sources.length

  if (preview && preview.notebookId === notebookId) {
    return <SourceReader notebookId={notebookId} target={preview} chunks={chunks} onAsk={onAsk} />
  }

  return (
    <section aria-label="来源" className="mo-nb-col mo-nb-sources">
      <header className="mo-nb-col-head">
        <h2>来源</h2>
        <span className="mo-nb-count">{sources.length}</span>
        {onCollapse ? (
          <button type="button" className="mo-icon-btn ml-auto" aria-label="收起来源栏" onClick={onCollapse}>
            <PanelLeftClose className="size-4" aria-hidden="true" />
          </button>
        ) : null}
      </header>
      <div className="px-3 pb-2">
        <Button type="button" variant="outline" className="w-full justify-center" onClick={() => openAddSource(notebookId, 'menu')}>
          <Plus aria-hidden="true" />
          添加来源
        </Button>
      </div>
      {sources.length > 0 ? (
        <label className="mo-nb-selectall">
          <span>全选来源</span>
          <input
            type="checkbox"
            checked={allOn}
            aria-label="全选来源"
            onChange={() => {
              for (const source of sources) {
                if (source.enabled === allOn) updateSource.mutate({ notebookId, sourceId: source.id, enabled: !allOn })
              }
            }}
          />
        </label>
      ) : null}
      <div className="mo-nb-col-body">
        {loading ? <p className="mo-nb-muted px-4 py-6" role="status">正在加载来源…</p> : null}
        {!loading && sources.length === 0 ? (
          <div className="mo-nb-empty-sources">
            <FolderGit2 aria-hidden="true" className="size-8 text-[var(--mo-cobalt)]" />
            <p className="font-medium text-[var(--mo-ink)]">添加一个代码仓库开始学习</p>
            <p>粘贴 GitHub 地址，或选择 MO 已分析过的仓库；也可以添加研究任务、网页、文本或文件。</p>
            <Button type="button" size="sm" onClick={() => openAddSource(notebookId, 'repo')}>
              <Plus aria-hidden="true" />
              添加代码仓库
            </Button>
          </div>
        ) : null}
        <ul className="mo-nb-source-list">
          {sources.map((source) => (
            <SourceRow key={source.id} notebookId={notebookId} source={source} />
          ))}
        </ul>
      </div>
    </section>
  )
}

function SourceRow({ notebookId, source }: { notebookId: string; source: NotebookSource }) {
  const [expanded, setExpanded] = useState(source.kind === 'repo')
  const [confirming, setConfirming] = useState(false)
  const updateSource = useUpdateSource()
  const deleteSource = useDeleteSource()
  const openSourcePreview = useAgentUiStore((state) => state.openSourcePreview)
  const isRepo = source.kind === 'repo'
  return (
    <li className={`mo-nb-source ${source.enabled ? '' : 'is-off'}`}>
      <div className="mo-nb-source-row">
        {isRepo ? (
          <button
            type="button"
            className="mo-icon-btn"
            aria-label={expanded ? '收起仓库结构' : '展开仓库结构'}
            aria-expanded={expanded}
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? <ChevronDown className="size-3.5" aria-hidden="true" /> : <ChevronRight className="size-3.5" aria-hidden="true" />}
          </button>
        ) : (
          <span className="mo-nb-source-icon"><SourceKindIcon kind={source.kind} /></span>
        )}
        <button
          type="button"
          className="mo-nb-source-main"
          onClick={() => openSourcePreview({ notebookId, sourceId: source.id })}
          title={source.title}
        >
          <span className="mo-nb-source-title">
            {isRepo ? <SourceKindIcon kind="repo" className="mr-1 inline size-3.5 align-[-2px] text-[var(--mo-cobalt)]" /> : null}
            {source.title}
          </span>
          <span className="mo-nb-source-sub">
            <b>{source.ref}</b> · {originLabel(source)}
            {source.status === 'failed' ? <em> · 导入失败</em> : null}
          </span>
        </button>
        <div className="mo-nb-source-actions">
          {confirming ? (
            <>
              <button type="button" className="mo-link-danger" onClick={() => deleteSource.mutate({ notebookId, sourceId: source.id })}>
                删除
              </button>
              <button type="button" className="mo-link-muted" onClick={() => setConfirming(false)}>取消</button>
            </>
          ) : (
            <button type="button" className="mo-icon-btn mo-hover-reveal" aria-label={`删除来源 ${source.title}`} onClick={() => setConfirming(true)}>
              <Trash2 className="size-3.5" aria-hidden="true" />
            </button>
          )}
          <input
            type="checkbox"
            checked={source.enabled}
            aria-label={`在对话中使用 ${source.title}`}
            onChange={(event) => updateSource.mutate({ notebookId, sourceId: source.id, enabled: event.target.checked })}
          />
        </div>
      </div>
      {isRepo && expanded ? <RepoTreeView notebookId={notebookId} source={source} /> : null}
    </li>
  )
}

function groupNodes(nodes: RepoTreeNode[]): [string, RepoTreeNode[]][] {
  const groups = new Map<string, RepoTreeNode[]>()
  for (const node of nodes) {
    const list = groups.get(node.group) ?? []
    list.push(node)
    groups.set(node.group, list)
  }
  return [...groups.entries()]
}

export function RepoTreeView({ notebookId, source }: { notebookId: string; source: NotebookSource }) {
  const tree = useRepoTree(notebookId, source.id)
  const update = useUpdateRepoTree()
  const openSourcePreview = useAgentUiStore((state) => state.openSourcePreview)
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({})
  if (tree.isLoading) return <p className="mo-nb-muted px-8 py-2 text-xs">正在读取仓库结构…</p>
  if (!tree.data) return null
  const disabled = tree.data.nodes.filter((node) => !node.enabled).map((node) => node.key)
  const toggle = (keys: string[], on: boolean) => {
    const next = new Set(disabled)
    for (const key of keys) {
      if (on) next.delete(key)
      else next.add(key)
    }
    update.mutate({ notebookId, sourceId: source.id, disabled: [...next] })
  }
  return (
    <div className={`mo-nb-tree ${source.enabled ? '' : 'is-off'}`} aria-label={`${source.title} 结构`}>
      {groupNodes(tree.data.nodes).map(([group, nodes]) => {
        const groupOn = nodes.every((node) => node.enabled)
        const folded = collapsed[group] ?? (group.startsWith('代码') && nodes.length > 6)
        return (
          <div key={group} className="mo-nb-tree-group">
            <div className="mo-nb-tree-group-head">
              <button type="button" className="mo-nb-tree-fold" onClick={() => setCollapsed((c) => ({ ...c, [group]: !folded }))} aria-expanded={!folded}>
                {folded ? <ChevronRight className="size-3" aria-hidden="true" /> : <ChevronDown className="size-3" aria-hidden="true" />}
                {group}
                <span className="mo-nb-muted">{nodes.length}</span>
              </button>
              <input
                type="checkbox"
                aria-label={`使用 ${group} 全部`}
                checked={groupOn}
                onChange={(event) => toggle(nodes.map((node) => node.key), event.target.checked)}
              />
            </div>
            {!folded ? (
              <ul>
                {nodes.map((node) => (
                  <li key={node.key} className={node.enabled ? '' : 'is-off'}>
                    <button
                      type="button"
                      className="mo-nb-tree-node"
                      title={node.role ?? node.label}
                      onClick={() => openSourcePreview({ notebookId, sourceId: source.id, highlightRef: node.refs[0] ?? null })}
                    >
                      <span className="truncate">{node.kind === 'file' ? node.label.split('/').pop() : node.label}</span>
                      {node.is_entry ? <span className="mo-nb-tag">入口</span> : null}
                      {node.kind === 'file' && node.role ? <span className="mo-nb-tree-role">{node.role}</span> : null}
                    </button>
                    <input
                      type="checkbox"
                      aria-label={`使用 ${node.label}`}
                      checked={node.enabled}
                      onChange={(event) => toggle([node.key], event.target.checked)}
                    />
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        )
      })}
    </div>
  )
}
