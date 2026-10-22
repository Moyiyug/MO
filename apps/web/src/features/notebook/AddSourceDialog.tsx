import { ArrowLeft, BookOpenText, FileUp, FolderGit2, Globe, LoaderCircle, ScrollText, Search, Type } from 'lucide-react'
import { useRef, useState, type ReactNode } from 'react'

import { notebookErrorText, useAddSource, useRepoOptions, useTaskOptions, useUploadSource } from '@/api/notebooks'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { useAgentUiStore, type AddSourceMode } from '@/stores/agentUiStore'
import type { NotebookSource } from '@/types/notebook'

import { relativeTime, taskStatusLabel } from './notebookText'

export interface AddSourceDialogProps {
  notebookId: string
  onAdded?: (source: NotebookSource, intent: 'review' | 'scout' | null) => void
}

const MODES: { mode: AddSourceMode; label: string; hint: string; icon: ReactNode; tone: string; recommended?: boolean }[] = [
  { mode: 'repo', label: '代码仓库', hint: 'GitHub 地址，或 MO 已分析过的仓库', icon: <FolderGit2 aria-hidden="true" />, tone: 'tone-blue', recommended: true },
  { mode: 'paper', label: '论文', hint: 'arXiv 编号 / 链接、DOI 或 PDF 地址', icon: <BookOpenText aria-hidden="true" />, tone: 'tone-rose' },
  { mode: 'task', label: '研究任务', hint: '按名称选择已有任务或报告', icon: <ScrollText aria-hidden="true" />, tone: 'tone-violet' },
  { mode: 'url', label: '网页', hint: '抓取正文，自动清洗', icon: <Globe aria-hidden="true" />, tone: 'tone-teal' },
  { mode: 'text', label: '粘贴文本', hint: '笔记、摘录、README', icon: <Type aria-hidden="true" />, tone: 'tone-amber' },
  { mode: 'file', label: '上传文件', hint: 'PDF / DOCX / MD / TXT', icon: <FileUp aria-hidden="true" />, tone: 'tone-green' },
]

export function AddSourceDialog({ notebookId, onAdded }: AddSourceDialogProps) {
  const state = useAgentUiStore((store) => store.addSource)
  const close = useAgentUiStore((store) => store.closeAddSource)
  const open = Boolean(state && state.notebookId === notebookId)
  const mode = state?.mode ?? 'menu'
  const intent = state?.intent ?? null
  const setMode = (next: AddSourceMode) => useAgentUiStore.getState().openAddSource(notebookId, next, intent)
  const done = (source: NotebookSource) => {
    close()
    onAdded?.(source, intent)
  }
  const title = mode === 'menu' ? '添加来源' : MODES.find((item) => item.mode === mode)?.label ?? '添加来源'

  return (
    <Dialog open={open} onOpenChange={(next) => (!next ? close() : undefined)}>
      <DialogContent className="mo-nb-dialog max-w-xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {mode !== 'menu' ? (
              <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon -ml-2" aria-label="返回来源类型" onClick={() => setMode('menu')}>
                <ArrowLeft aria-hidden="true" />
              </button>
            ) : null}
            {title}
          </DialogTitle>
          <DialogDescription>
            {intent === 'review' || intent === 'scout'
              ? '先选择要处理的研究任务，选好后会直接发起对应流程。'
              : '来源会进入对话上下文，回答会用 [S1.2] 这样的角标引用它们。'}
          </DialogDescription>
        </DialogHeader>
        {mode === 'menu' ? (
          <div className="mo-nb-source-types">
            {MODES.map((item) => (
              <button key={item.mode} type="button" className={item.tone} onClick={() => setMode(item.mode)}>
                <span className="mo-nb-source-type-icon">{item.icon}</span>
                <b>{item.label}{item.recommended ? <span className="ui-tag mo-nb-source-type-rec">推荐</span> : null}</b>
                <small>{item.hint}</small>
              </button>
            ))}
          </div>
        ) : null}
        <div key={mode} className="mo-nb-dialog-pane">
        {mode === 'repo' ? <RepoForm notebookId={notebookId} onDone={done} /> : null}
        {mode === 'paper' ? <PaperForm notebookId={notebookId} onDone={done} /> : null}
        {mode === 'task' ? <TaskPicker notebookId={notebookId} onDone={done} /> : null}
        {mode === 'url' ? <UrlForm notebookId={notebookId} onDone={done} /> : null}
        {mode === 'text' ? <TextForm notebookId={notebookId} onDone={done} /> : null}
        {mode === 'file' ? <FileForm notebookId={notebookId} onDone={done} /> : null}
        </div>
      </DialogContent>
    </Dialog>
  )
}

function ErrorLine({ error }: { error: unknown }) {
  if (!error) return null
  return (
    <p role="alert" className="text-sm text-[var(--mo-danger)]">
      {notebookErrorText(error, '添加失败，请稍后重试。')}
    </p>
  )
}

function RepoForm({ notebookId, onDone }: { notebookId: string; onDone: (source: NotebookSource) => void }) {
  const [url, setUrl] = useState('')
  const [query, setQuery] = useState('')
  const add = useAddSource()
  const options = useRepoOptions(query)
  const submit = (payload: { url?: string; task_id?: string }) =>
    add.mutate({ notebookId, payload: { kind: 'repo', ...payload } }, { onSuccess: onDone })
  return (
    <div className="grid gap-4">
      <form
        className="grid gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          if (url.trim()) submit({ url: url.trim() })
        }}
      >
        <label className="text-sm font-medium" htmlFor="nb-repo-url">GitHub 仓库地址</label>
        <div className="flex gap-2">
          <Input id="nb-repo-url" placeholder="https://github.com/nmslib/hnswlib" value={url} onChange={(e) => setUrl(e.target.value)} disabled={add.isPending} />
          <Button type="submit" disabled={!url.trim() || add.isPending}>
            {add.isPending ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : null}
            {add.isPending ? '正在读取…' : '添加'}
          </Button>
        </div>
        <p className="mo-nb-muted text-xs">如果 MO 已分析过这个仓库，会直接复用分析结果（调用路径、代码片段、论文证据），无需访问 GitHub。</p>
      </form>
      <ErrorLine error={add.error} />
      <div className="grid gap-2">
        <div className="flex items-center justify-between">
          <p className="text-sm font-medium">MO 已分析的仓库 <span className="mo-nb-muted font-normal">· 离线可用</span></p>
        </div>
        <div className="mo-nb-search">
          <Search className="size-4" aria-hidden="true" />
          <input aria-label="搜索已分析的仓库" placeholder="按仓库名或任务名搜索" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <ul className="mo-nb-pick-list">
          {(options.data ?? []).map((option) => (
            <li key={option.repo_url}>
              <button type="button" disabled={add.isPending} onClick={() => submit({ url: option.repo_url, task_id: option.task_id })}>
                <FolderGit2 className="size-4 shrink-0 text-[var(--mo-cobalt)]" aria-hidden="true" />
                <span className="min-w-0">
                  <b>{option.repo_name}</b>
                  <small className="truncate">
                    {option.has_call_paths ? '含调用路径与代码片段' : '含仓库卡片'} · 来自「{option.task_title}」 · {relativeTime(option.analyzed_at)}
                  </small>
                </span>
              </button>
            </li>
          ))}
          {options.data && options.data.length === 0 ? <li className="mo-nb-muted px-2 py-3 text-sm">没有匹配的已分析仓库。</li> : null}
        </ul>
      </div>
    </div>
  )
}

export function TaskPicker({ notebookId, onDone }: { notebookId: string; onDone: (source: NotebookSource) => void }) {
  const [query, setQuery] = useState('')
  const options = useTaskOptions(query)
  const add = useAddSource()
  return (
    <div className="grid gap-3">
      <div className="mo-nb-search">
        <Search className="size-4" aria-hidden="true" />
        <input autoFocus aria-label="搜索研究任务" placeholder="输入主题，例如：hnswlib、YOLO 训练流程" value={query} onChange={(e) => setQuery(e.target.value)} />
      </div>
      <ErrorLine error={add.error} />
      <ul className="mo-nb-pick-list" aria-label="研究任务">
        {(options.data ?? []).map((option) => (
          <li key={option.task_id}>
            <button
              type="button"
              disabled={add.isPending}
              onClick={() => add.mutate({ notebookId, payload: { kind: 'task', task_id: option.task_id } }, { onSuccess: onDone })}
            >
              <ScrollText className="size-4 shrink-0 text-[var(--mo-cobalt)]" aria-hidden="true" />
              <span className="min-w-0">
                <b className="line-clamp-2">{option.title}</b>
                <small>
                  {taskStatusLabel(option.status)}
                  {option.has_report ? ' · 有报告' : ''} · 更新于 {relativeTime(option.updated_at)}
                </small>
              </span>
            </button>
          </li>
        ))}
        {options.isLoading ? <li className="mo-nb-muted px-2 py-3 text-sm">正在加载…</li> : null}
        {options.data && options.data.length === 0 ? <li className="mo-nb-muted px-2 py-3 text-sm">没有找到匹配的研究任务。</li> : null}
      </ul>
    </div>
  )
}

function PaperForm({ notebookId, onDone }: { notebookId: string; onDone: (source: NotebookSource) => void }) {
  const [ref, setRef] = useState('')
  const add = useAddSource()
  return (
    <form
      className="grid gap-3"
      onSubmit={(event) => {
        event.preventDefault()
        if (ref.trim()) add.mutate({ notebookId, payload: { kind: 'paper', url: ref.trim() } }, { onSuccess: onDone })
      }}
    >
      <Input autoFocus aria-label="论文地址" placeholder="1603.09320 或 https://arxiv.org/abs/1603.09320" value={ref} onChange={(e) => setRef(e.target.value)} disabled={add.isPending} />
      <p className="mo-nb-muted text-xs">按页解析全文，回答会标出页码（如「p.5 [S3.12]」）。拿不到全文时只导入摘要，并在来源上标「仅摘要」。</p>
      <ErrorLine error={add.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={!ref.trim() || add.isPending}>
          {add.isPending ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : null}
          {add.isPending ? '正在读取论文…' : '添加论文'}
        </Button>
      </div>
    </form>
  )
}

function UrlForm({ notebookId, onDone }: { notebookId: string; onDone: (source: NotebookSource) => void }) {
  const [url, setUrl] = useState('')
  const add = useAddSource()
  return (
    <form
      className="grid gap-3"
      onSubmit={(event) => {
        event.preventDefault()
        if (url.trim()) add.mutate({ notebookId, payload: { kind: 'url', url: url.trim() } }, { onSuccess: onDone })
      }}
    >
      <Input autoFocus aria-label="网页地址" placeholder="https://…" value={url} onChange={(e) => setUrl(e.target.value)} disabled={add.isPending} />
      <p className="mo-nb-muted text-xs">只抓取公开网页正文（≤ 3 MB，12 秒超时），不访问内网地址。境外站点在当前网络下可能无法访问，可改用「粘贴文本」。</p>
      <ErrorLine error={add.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={!url.trim() || add.isPending}>
          {add.isPending ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : null}
          {add.isPending ? '正在抓取…' : '添加网页'}
        </Button>
      </div>
    </form>
  )
}

function TextForm({ notebookId, onDone }: { notebookId: string; onDone: (source: NotebookSource) => void }) {
  const [title, setTitle] = useState('')
  const [text, setText] = useState('')
  const add = useAddSource()
  return (
    <form
      className="grid gap-3"
      onSubmit={(event) => {
        event.preventDefault()
        if (text.trim()) add.mutate({ notebookId, payload: { kind: 'text', text, title: title.trim() || undefined } }, { onSuccess: onDone })
      }}
    >
      <Input aria-label="标题（可选）" placeholder="标题（可选）" value={title} onChange={(e) => setTitle(e.target.value)} />
      <Textarea autoFocus aria-label="粘贴文本" rows={10} placeholder="粘贴正文…" value={text} onChange={(e) => setText(e.target.value)} />
      <ErrorLine error={add.error} />
      <div className="flex justify-end">
        <Button type="submit" disabled={!text.trim() || add.isPending}>添加文本</Button>
      </div>
    </form>
  )
}

function FileForm({ notebookId, onDone }: { notebookId: string; onDone: (source: NotebookSource) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const upload = useUploadSource()
  return (
    <div className="grid gap-3">
      <button
        type="button"
        className="mo-nb-drop"
        disabled={upload.isPending}
        onClick={() => input.current?.click()}
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault()
          const file = event.dataTransfer.files?.[0]
          if (file) upload.mutate({ notebookId, file }, { onSuccess: onDone })
        }}
      >
        <FileUp className="size-6" aria-hidden="true" />
        {upload.isPending ? '正在解析…' : '点击选择或拖入文件（PDF / DOCX / MD / TXT，≤ 15 MB）'}
      </button>
      <input
        ref={input}
        type="file"
        className="hidden"
        aria-label="选择文件"
        accept=".pdf,.docx,.md,.markdown,.txt,.csv,.json,.rst,.html"
        onChange={(event) => {
          const file = event.target.files?.[0]
          if (file) upload.mutate({ notebookId, file }, { onSuccess: onDone })
          event.target.value = ''
        }}
      />
      <ErrorLine error={upload.error} />
    </div>
  )
}
