import { FolderGit2, LayoutGrid, List, MoreVertical, NotebookTabs, Plus, Search } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { useArchiveConversation, useCreateConversation } from '@/api/conversations'
import { useQueryClient } from '@tanstack/react-query'

import { notebookKeys, useNotebooks, useRenameNotebook, useTaskOptions } from '@/api/notebooks'
import { routePaths } from '@/app/routePaths'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import type { NotebookSummary } from '@/types/notebook'

import { maskTaskIds, notebookTitle, relativeTime } from './notebookText'

type SortKey = 'recent' | 'title'

export function NotebookListView() {
  const [query, setQuery] = useState('')
  const [sort, setSort] = useState<SortKey>('recent')
  const [view, setView] = useState<'grid' | 'list'>('grid')
  const notebooks = useNotebooks(query.trim())
  const taskOptions = useTaskOptions('')
  const create = useCreateConversation()
  const navigate = useNavigate()
  const titleById = useMemo(
    () => Object.fromEntries((taskOptions.data ?? []).map((task) => [task.task_id, task.title])),
    [taskOptions.data],
  )
  const items = useMemo(() => {
    const list = [...(notebooks.data?.items ?? [])]
    if (sort === 'title') list.sort((a, b) => notebookTitle(a.title, titleById).localeCompare(notebookTitle(b.title, titleById), 'zh-CN'))
    return list
  }, [notebooks.data, sort, titleById])

  const createNotebook = () =>
    create.mutate({}, { onSuccess: (conversation) => navigate(routePaths.agent.conversation(conversation.id)) })

  return (
    <div className="mo-nb-list-page">
      <header className="mo-nb-list-head">
        <div>
          <p className="mo-nb-guide-kicker"><NotebookTabs className="size-3.5" aria-hidden="true" />MO 笔记本</p>
          <h1>笔记本</h1>
          <p className="mo-nb-muted">每个笔记本保存来源、对话、Studio 产出和笔记，下次打开原样恢复。</p>
        </div>
        <Button type="button" onClick={createNotebook} disabled={create.isPending}>
          <Plus aria-hidden="true" />新建笔记本
        </Button>
      </header>
      <div className="mo-nb-list-tools">
        <div className="mo-nb-search">
          <Search className="size-4" aria-hidden="true" />
          <input aria-label="搜索笔记本" placeholder="按名称搜索" value={query} onChange={(event) => setQuery(event.target.value)} />
        </div>
        <select aria-label="排序" className="mo-nb-select" value={sort} onChange={(event) => setSort(event.target.value as SortKey)}>
          <option value="recent">最近更新</option>
          <option value="title">按名称</option>
        </select>
        <div className="mo-seg" role="group" aria-label="视图">
          <button type="button" aria-pressed={view === 'grid'} aria-label="网格视图" onClick={() => setView('grid')}><LayoutGrid className="size-4" aria-hidden="true" /></button>
          <button type="button" aria-pressed={view === 'list'} aria-label="列表视图" onClick={() => setView('list')}><List className="size-4" aria-hidden="true" /></button>
        </div>
      </div>
      {notebooks.isLoading ? <p role="status" className="mo-nb-muted py-10">正在加载笔记本…</p> : null}
      {notebooks.isError ? <p role="alert" className="py-10 text-[var(--mo-danger)]">笔记本列表暂时无法加载。</p> : null}
      <ul className={view === 'grid' ? 'mo-nb-cards' : 'mo-nb-rows'} aria-label="笔记本列表">
        {view === 'grid' ? (
          <li>
            <button type="button" className="mo-nb-card mo-nb-card-new" onClick={createNotebook} disabled={create.isPending}>
              <Plus className="size-6" aria-hidden="true" />
              <b>新建笔记本</b>
              <small>从一个代码仓库开始学习</small>
            </button>
          </li>
        ) : null}
        {items.map((item) => (
          <NotebookCard key={item.id} item={item} titleById={titleById} />
        ))}
      </ul>
      {!notebooks.isLoading && items.length === 0 && query ? <p className="mo-nb-muted py-6">没有匹配「{query}」的笔记本。</p> : null}
    </div>
  )
}

function NotebookCard({ item, titleById }: { item: NotebookSummary; titleById: Record<string, string> }) {
  const [menu, setMenu] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [value, setValue] = useState(item.title)
  const rename = useRenameNotebook()
  const archive = useArchiveConversation()
  const queryClient = useQueryClient()
  const title = notebookTitle(item.title, titleById)
  const topics = item.task_titles.map((topic) => maskTaskIds(topic, titleById)).slice(0, 2)
  return (
    <li className="mo-nb-card-wrap">
      <Link to={routePaths.agent.conversation(item.id)} className="mo-nb-card">
        <span className="mo-nb-card-icon"><FolderGit2 className="size-5" aria-hidden="true" /></span>
        <b className="mo-nb-card-title">{title}</b>
        <small className="mo-nb-card-meta">
          {relativeTime(item.updated_at)} · {item.source_count} 个来源{item.note_count ? ` · ${item.note_count} 条笔记` : ''}
        </small>
        {topics.length ? (
          <span className="mo-nb-card-topics">
            {topics.map((topic) => <em key={topic}>{topic}</em>)}
          </span>
        ) : null}
      </Link>
      <button type="button" className="mo-nb-card-menu mo-icon-btn" aria-label={`${title} 更多操作`} aria-expanded={menu} onClick={() => setMenu((open) => !open)}>
        <MoreVertical className="size-4" aria-hidden="true" />
      </button>
      {menu ? (
        <div className="mo-nb-menu" role="menu">
          <button type="button" role="menuitem" onClick={() => { setMenu(false); setValue(item.title); setRenaming(true) }}>重命名</button>
          <button type="button" role="menuitem" className="mo-danger-text" onClick={() => { setMenu(false); setDeleting(true) }}>删除</button>
        </div>
      ) : null}
      <Dialog open={renaming} onOpenChange={setRenaming}>
        <DialogContent className="mo-nb-dialog max-w-md">
          <DialogHeader>
            <DialogTitle>重命名笔记本</DialogTitle>
            <DialogDescription>名称会显示在列表和笔记本顶部。</DialogDescription>
          </DialogHeader>
          <input className="mo-quiz-input" aria-label="新名称" value={value} maxLength={200} onChange={(event) => setValue(event.target.value)} />
          <DialogFooter>
            <Button variant="outline" onClick={() => setRenaming(false)}>取消</Button>
            <Button disabled={!value.trim() || rename.isPending} onClick={() => rename.mutate({ notebookId: item.id, title: value.trim() }, { onSuccess: () => setRenaming(false) })}>保存</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <Dialog open={deleting} onOpenChange={setDeleting}>
        <DialogContent className="mo-nb-dialog max-w-md">
          <DialogHeader>
            <DialogTitle>删除「{title}」？</DialogTitle>
            <DialogDescription>笔记本会从列表移除（归档），关联的研究任务不受影响。</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleting(false)}>取消</Button>
            <Button variant="destructive" disabled={archive.isPending} onClick={() => archive.mutate(item.id, { onSuccess: () => { setDeleting(false); void queryClient.invalidateQueries({ queryKey: notebookKeys.all }) } })}>删除</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </li>
  )
}
