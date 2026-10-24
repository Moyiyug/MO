import { ChevronDown, FolderGit2, LayoutGrid, List, MoreVertical, NotebookTabs, Pencil, Plus, ScrollText, Search, Trash2 } from 'lucide-react'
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
import { Menu } from '@/components/ui/menu'
import { Segmented } from '@/components/ui/segmented'
import type { NotebookSummary } from '@/types/notebook'

import { maskTaskIds, notebookTitle, relativeTime } from './notebookText'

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
  const notebooks = useNotebooks(query.trim())
  const taskOptions = useTaskOptions('')
  const create = useCreateConversation()
  const navigate = useNavigate()
  const titleById = useMemo(
    () => Object.fromEntries((taskOptions.data ?? []).map((task) => [task.task_id, task.title])),
    [taskOptions.data],
  )
  const items = useMemo(() => {
    // 开题 is only under /proposals (sidebar). Never mix into notebook home grid/list/search/sort.
    const list = [...(notebooks.data?.items ?? [])].filter((item) => !isProposalNotebook(item))
    if (sort === 'title') list.sort((a, b) => notebookTitle(a.title, titleById).localeCompare(notebookTitle(b.title, titleById), 'zh-CN'))
    return list
  }, [notebooks.data, sort, titleById])

  const createNotebook = () =>
    create.mutate({}, { onSuccess: (conversation) => navigate(routePaths.agent.conversation(conversation.id)) })

  return (
    <div className="mo-nb-list-page">
      {/* AUDIT G1: the one 新建笔记本 lives in the global header; no duplicate button or dashed card here */}
      <header className="mo-page-head">
        <div className="min-w-0">
          <h1>笔记本</h1>
          <p>每个笔记本保存来源、对话、Studio 产出和笔记，下次打开原样恢复。</p>
        </div>
      </header>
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
      {notebooks.isLoading ? <ul className="mo-nb-cards" aria-hidden="true">{[0, 1, 2, 3].map((i) => <li key={i} className="mo-nb-card-skel" />)}</ul> : null}
      {notebooks.isError ? <p role="alert" className="ui-callout ui-callout--danger">笔记本列表暂时无法加载。</p> : null}
      {!notebooks.isLoading && !notebooks.isError && items.length === 0 && !query ? (
        <div className="mo-nb-list-empty">
          <span className="mo-nb-hero-mark"><NotebookTabs aria-hidden="true" /></span>
          <p>还没有笔记本。从一个代码仓库开始学习吧。</p>
          <Button type="button" onClick={createNotebook} disabled={create.isPending}><Plus aria-hidden="true" />新建笔记本</Button>
        </div>
      ) : null}
      <ul className={view === 'grid' ? 'mo-nb-cards' : 'mo-nb-rows'} aria-label="笔记本列表">
        {items.map((item) => (
          <NotebookCard key={item.id} item={item} titleById={titleById} />
        ))}
      </ul>
      {!notebooks.isLoading && items.length === 0 && query ? <p className="mo-nb-muted py-6">没有匹配「{query}」的笔记本。</p> : null}
    </div>
  )
}

function NotebookCard({ item, titleById }: { item: NotebookSummary; titleById: Record<string, string> }) {
  const [renaming, setRenaming] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [value, setValue] = useState(item.title)
  const rename = useRenameNotebook()
  const archive = useArchiveConversation()
  const queryClient = useQueryClient()
  const title = notebookTitle(item.title, titleById)
  const topics = item.task_titles.map((topic) => maskTaskIds(topic, titleById)).slice(0, 1)
  const tone = TONES[[...item.id].reduce((sum, ch) => sum + ch.charCodeAt(0), 0) % TONES.length]
  return (
    <li className={`mo-nb-card-wrap ${tone}`}>
      <Link to={routePaths.agent.conversation(item.id)} className="mo-nb-card">
        <span className="mo-nb-card-icon">{item.task_titles.length ? <ScrollText aria-hidden="true" /> : <FolderGit2 aria-hidden="true" />}</span>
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
      <Menu
        label={`${title} 操作`}
        className="mo-nb-card-menu"
        items={[
          { key: 'rename', label: '重命名', icon: <Pencil aria-hidden="true" />, onSelect: () => { setValue(item.title); setRenaming(true) } },
          { key: 'delete', label: '删除', icon: <Trash2 aria-hidden="true" />, danger: true, onSelect: () => setDeleting(true) },
        ]}
        trigger={(props) => (
          <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label={`${title} 更多操作`} {...props}>
            <MoreVertical aria-hidden="true" />
          </button>
        )}
      />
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
