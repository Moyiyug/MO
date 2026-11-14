import { ChevronDown, Plus, FolderGit2, LayoutGrid, List, MoreVertical, Pencil, ScrollText, Search, Trash2 } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { useArchiveConversation } from '@/api/conversations'
import { useQueryClient } from '@tanstack/react-query'

import { notebookKeys, useNotebooks, useRenameNotebook, useTaskOptions } from '@/api/notebooks'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { QueryState } from '@/components/common/QueryState'
import { StudioPageHeader } from '@/components/common/StudioPageHeader'
import libraryArt from '@/assets/art/library-book.png'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Menu } from '@/components/ui/menu'
import { Segmented } from '@/components/ui/segmented'
import type { NotebookSummary } from '@/types/notebook'

import { maskTaskIds, notebookTitle, relativeTime } from './notebookText'
import { NotebookTitleEditor } from './NotebookTitleEditor'

type SortKey = 'recent' | 'title'


/** kind=proposal is canonical; title「开题：」covers any legacy row missing kind. */
function isProposalNotebook(item: NotebookSummary): boolean {
  if (item.kind === 'proposal') return true
  const title = (item.title || '').trim()
  return title.startsWith('开题：') || title.startsWith('开题:')
}

const TONES = ['tone-blue', 'tone-violet', 'tone-teal', 'tone-amber', 'tone-rose', 'tone-green']

export function NotebookListView() {
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<SortKey>('recent')
  const [view, setView] = useState<'grid' | 'list'>('grid')
  const search = query.trim()
  const notebooks = useNotebooks(search)
  const queryClient = useQueryClient()
  const [lastSearch, setLastSearch] = useState<string | null>(null)
  if (notebooks.isSuccess && !notebooks.isPlaceholderData && lastSearch !== search) setLastSearch(search)
  const displayed = notebooks.data ?? (lastSearch !== null ? queryClient.getQueryData<typeof notebooks.data>(notebookKeys.list(lastSearch)) : undefined)
  const taskOptions = useTaskOptions('')
  const titleById = useMemo(
    () => Object.fromEntries((taskOptions.data ?? []).map((task) => [task.task_id, task.title])),
    [taskOptions.data],
  )
  const items = useMemo(() => {
    // 开题 is only under /proposals (sidebar). Never mix into notebook home grid/list/search/sort.
    const list = [...(displayed?.items ?? [])].filter((item) => !isProposalNotebook(item))
    if (sort === 'title') list.sort((a, b) => notebookTitle(a.title, titleById).localeCompare(notebookTitle(b.title, titleById), 'zh-CN'))
    return list
  }, [displayed, sort, titleById])
  const showEmpty = !notebooks.isError && !notebooks.isFetching && !notebooks.isPlaceholderData && items.length === 0

  return (
    <div className="mo-nb-list-page m3-notebook-list">
      <StudioPageHeader title="笔记本" eyebrow="你的知识收藏室" description="让零散的来源，慢慢长成自己的知识。" artwork={libraryArt}
        actions={<Link to={routePaths.agent.new()} className="m3-btn m3-btn--filled"><Plus aria-hidden="true" />新建笔记本</Link>} />
      <div className="mo-filterbar">
        <label className="mo-filter-search">
          <Search aria-hidden="true" />
          <input aria-label="搜索笔记本" placeholder="按名称搜索" value={query} onChange={(event) => setQuery(event.target.value)} />
        </label>
        <label className="mo-filter-select">
          <select aria-label="排序" value={sort} onChange={(event) => setSort(event.target.value as SortKey)}>
            <option value="recent">最近更新</option>
            <option value="title">按名称</option>
          </select>
          <ChevronDown aria-hidden="true" />
        </label>
        <Segmented
          ariaLabel="视图"
          value={view}
          onChange={setView}
          options={[
            { value: 'grid', label: <LayoutGrid aria-hidden="true" />, ariaLabel: '网格视图' },
            { value: 'list', label: <List aria-hidden="true" />, ariaLabel: '列表视图' },
          ]}
        />
      </div>
      <QueryState
        isLoading={notebooks.isLoading}
        isError={notebooks.isError}
        error={notebooks.error}
        hasData={Boolean(displayed)}
        onRetry={() => void notebooks.refetch()}
        isEmpty={showEmpty && !search}
        isNoMatch={showEmpty && Boolean(search)}
        emptyTitle={search ? undefined : '还没有笔记本'}
        emptyDescription={search ? '试试其他名称，或清除搜索。' : '新建笔记本后即可添加来源。'}
        emptyAction={search ? { label: '清除搜索', onClick: () => setQuery('') } : undefined}
        loadingSkeleton={<ul className="mo-nb-cards" aria-hidden="true">{[0, 1, 2, 3].map((i) => <li key={i} className="mo-nb-card-skel" />)}</ul>}
      >
        {notebooks.isFetching && notebooks.isPlaceholderData ? <p role="status" className="m3-control-text text-m3-on-surface-variant">正在搜索笔记本…</p> : null}
        <ul className={view === 'grid' ? 'mo-nb-cards' : 'mo-nb-rows'} aria-label="笔记本列表">
          {items.map((item) => (
            <NotebookCard key={item.id} item={item} titleById={titleById} />
          ))}
        </ul>
      </QueryState>
    </div>
  )
}

function NotebookCard({ item, titleById }: { item: NotebookSummary; titleById: Record<string, string> }) {
  const [renaming, setRenaming] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const rename = useRenameNotebook()
  const archive = useArchiveConversation()
  const trigger = useRef<HTMLButtonElement>(null)
  const queryClient = useQueryClient()
  const title = notebookTitle(item.title, titleById)
  const topics = item.task_titles.map((topic) => maskTaskIds(topic, titleById)).slice(0, 1)
  const tone = TONES[[...item.id].reduce((sum, ch) => sum + ch.charCodeAt(0), 0) % TONES.length]
  return (
    <li className={`mo-nb-card-wrap ${tone}`}>
      <Link to={routePaths.agent.conversation(item.id)} className="mo-nb-card">
        <span className="mo-nb-card-icon">{item.task_titles.length ? <ScrollText aria-hidden="true" /> : <FolderGit2 aria-hidden="true" />}</span>
        <b className="mo-nb-card-title" title={title}>{title}</b>
        <small className="mo-nb-card-meta">
          {relativeTime(item.updated_at)} · {item.source_count} 个来源{item.note_count ? ` · ${item.note_count} 条笔记` : ''}
          {item.status === 'archived' ? ' · 已归档' : item.source_count === 0 ? ' · 待添加来源' : ''}
        </small>
        {topics.length ? (
          <span className="mo-nb-card-topics">
            {topics.map((topic) => <em key={topic}>{topic}</em>)}
          </span>
        ) : null}
      </Link>
      <Menu
        label={`${title} 操作`}
        className="mo-nb-card-menu"
        items={[
          { key: 'rename', label: '重命名', icon: <Pencil aria-hidden="true" />, onSelect: () => setRenaming(true) },
          { key: 'delete', label: '删除', icon: <Trash2 aria-hidden="true" />, danger: true, onSelect: () => { archive.reset(); setDeleting(true) } },
        ]}
        trigger={(props) => (
          <button ref={trigger} type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label={`${title} 更多操作`} {...props}>
            <MoreVertical aria-hidden="true" />
          </button>
        )}
      />
      <Dialog open={renaming} onOpenChange={(next) => { if (!rename.isPending) setRenaming(next) }}>
        <DialogContent className="max-w-md" returnFocusRef={trigger}>
          <DialogHeader>
            <DialogTitle>重命名笔记本</DialogTitle>
            <DialogDescription>名称会显示在列表和笔记本顶部。</DialogDescription>
          </DialogHeader>
          {renaming ? <NotebookTitleEditor
            title={item.title || title}
            label="新名称"
            failure="笔记本名称没有保存"
            onSave={(next, callbacks) => rename.mutate({ notebookId: item.id, title: next }, callbacks)}
            onClose={() => setRenaming(false)}
          /> : null}
        </DialogContent>
      </Dialog>
      <Dialog open={deleting} onOpenChange={(next) => { if (!archive.isPending) setDeleting(next) }}>
        <DialogContent className="max-w-md" returnFocusRef={trigger}>
          <DialogHeader>
            <DialogTitle className="[overflow-wrap:anywhere]">删除「{title}」？</DialogTitle>
            <DialogDescription>笔记本会从列表移除（归档），关联的研究任务不受影响。</DialogDescription>
          </DialogHeader>
          {archive.isError ? <ActionFeedback state="submit-error" title="笔记本没有归档" description="请重试。" /> : null}
          <DialogFooter>
            <Button variant="outline" disabled={archive.isPending} onClick={() => setDeleting(false)}>取消</Button>
            <Button variant="destructive" disabled={archive.isPending} onClick={() => archive.mutate(item.id, { onSuccess: () => { setDeleting(false); void queryClient.invalidateQueries({ queryKey: notebookKeys.all }) } })}>
              {archive.isPending ? '正在归档…' : '删除'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </li>
  )
}
