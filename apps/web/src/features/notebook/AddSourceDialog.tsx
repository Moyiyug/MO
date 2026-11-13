import { ArrowLeft, BookOpenText, FileUp, FolderGit2, Globe, ScrollText, Search, Type } from 'lucide-react'
import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react'

import { MOError } from '@/api/client'
import { useAddSource, useRepoOptions, useTaskOptions, useUploadSource } from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { QueryState } from '@/components/common/QueryState'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'
import { useAgentUiStore, type AddSourceMode } from '@/stores/agentUiStore'
import type { NotebookSource, NotebookSourceCreate } from '@/types/notebook'

import { sourceImportError } from './sourceImportError'
import { relativeTime, taskStatusLabel } from './notebookText'
import { notebookWriteUnconfirmed } from './notebookWrites'

export interface AddSourceDialogProps {
  notebookId: string
  onAdded?: (source: NotebookSource, intent: 'review' | 'scout' | null) => void
}

const MODES = [
  { mode: 'repo', label: '代码仓库', hint: 'GitHub 地址或已分析的仓库', Icon: FolderGit2 },
  { mode: 'paper', label: '论文', hint: 'arXiv 编号、DOI 或 PDF 地址', Icon: BookOpenText },
  { mode: 'task', label: '研究任务', hint: '选择已有任务或报告', Icon: ScrollText },
  { mode: 'url', label: '网页', hint: '导入公开网页正文', Icon: Globe },
  { mode: 'text', label: '粘贴文本', hint: '笔记、摘录、README', Icon: Type },
  { mode: 'file', label: '上传文件', hint: 'PDF、DOCX、MD、TXT 等', Icon: FileUp },
] as const

export function AddSourceDialog({ notebookId, onAdded }: AddSourceDialogProps) {
  const state = useAgentUiStore((store) => store.addSource)
  if (state?.notebookId !== notebookId) return null
  return <AddSourceSession key={notebookId} notebookId={notebookId} mode={state.mode} intent={state.intent ?? null} onAdded={onAdded} />
}

function AddSourceSession({ notebookId, mode, intent, onAdded }: AddSourceDialogProps & {
  mode: AddSourceMode
  intent: 'review' | 'scout' | null
}) {
  const add = useAddSource()
  const upload = useUploadSource()
  const [busy, setBusy] = useState(false)
  const [errors, setErrors] = useState<Partial<Record<AddSourceMode, unknown>>>({})
  const [repo, setRepo] = useState('')
  const [repoQuery, setRepoQuery] = useState('')
  const [taskQuery, setTaskQuery] = useState('')
  const [paper, setPaper] = useState('')
  const [url, setUrl] = useState('')
  const [title, setTitle] = useState('')
  const [text, setText] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const submitting = useRef(false)
  const composing = useRef(false)
  const filePicker = useRef<HTMLInputElement>(null)
  const titleRef = useRef<HTMLHeadingElement>(null)
  const trigger = useRef(document.activeElement instanceof HTMLElement ? document.activeElement : null)
  const repoOptions = useRepoOptions(repoQuery, mode === 'repo')
  const taskOptions = useTaskOptions(taskQuery, mode === 'task')
  const error = errors[mode]
  const unknown = notebookWriteUnconfirmed(error)
  const close = () => {
    if (!submitting.current) useAgentUiStore.getState().closeAddSource()
  }
  const setMode = (next: AddSourceMode) => {
    if (submitting.current) return
    composing.current = false
    useAgentUiStore.getState().openAddSource(notebookId, next, intent)
    requestAnimationFrame(() => titleRef.current?.focus({ preventScroll: true }))
  }

  async function importSource(input: NotebookSourceCreate | File) {
    if (submitting.current || composing.current || unknown) return
    submitting.current = true
    setBusy(true)
    setErrors((previous) => ({ ...previous, [mode]: null }))
    try {
      const source = input instanceof File
        ? await upload.mutateAsync({ notebookId, file: input })
        : await add.mutateAsync({ notebookId, payload: input })
      if (useAgentUiStore.getState().addSource?.notebookId === notebookId) {
        useAgentUiStore.getState().closeAddSource()
        onAdded?.(source, intent)
      }
    } catch (error) {
      setErrors((previous) => ({ ...previous, [mode]: error }))
    } finally {
      submitting.current = false
      setBusy(false)
    }
  }

  function formSubmit(payload: NotebookSourceCreate | null) {
    return (event: FormEvent) => {
      event.preventDefault()
      if (payload) void importSource(payload)
    }
  }

  const blocked = busy || unknown
  const composingProps = {
    onCompositionStart: () => { composing.current = true },
    onCompositionEnd: () => { composing.current = false },
    onKeyDown: (event: KeyboardEvent<HTMLInputElement>) => {
      if (event.key === 'Enter' && !shouldSubmitOnEnter(event, composing.current)) event.preventDefault()
    },
  }
  const feedback = error ? (
    <ActionFeedback
      state={unknown ? 'unknown' : 'submit-error'}
      title={unknown ? undefined : '添加失败'}
      description={unknown ? '暂时无法确认是否已添加。请关闭后在来源列表核对。' : sourceImportError(error instanceof MOError ? error.errorCode : undefined)}
    />
  ) : null

  const pickedFile = (next: File | undefined) => {
    if (next && !blocked) setFile(next)
  }

  return (
    <Dialog open onOpenChange={(next) => { if (!next) close() }}>
      <DialogContent className="m3-source-import max-w-xl" returnFocusRef={trigger}>
        <DialogHeader>
          <DialogTitle ref={titleRef} tabIndex={-1} className="flex items-center gap-2">
            {mode !== 'menu' ? <Button type="button" size="icon" variant="ghost" disabled={busy} aria-label="返回来源类型" onClick={() => setMode('menu')}><ArrowLeft aria-hidden="true" /></Button> : null}
            {MODES.find((item) => item.mode === mode)?.label ?? '添加来源'}
          </DialogTitle>
          <DialogDescription>
            {intent === 'review' || intent === 'scout' ? '选择要处理的研究任务，选好后会发起对应流程。' : '添加后，可以选择哪些来源参与对话。'}
          </DialogDescription>
        </DialogHeader>
        {mode === 'menu' ? (
          <div className="m3-source-types">
            {MODES.map(({ mode: type, Icon, label, hint }) => (
              <button key={type} type="button" onClick={() => setMode(type)}>
                <Icon className="size-5" aria-hidden="true" />
                <b>{label}</b>
                <span>{hint}</span>
              </button>
            ))}
          </div>
        ) : null}
        {mode === 'repo' ? (
          <div className="grid gap-4">
            <form className="grid gap-2" onSubmit={formSubmit(repo.trim() ? { kind: 'repo', url: repo.trim() } : null)}>
              <label htmlFor="nb-repo-url" className="m3-control-text">GitHub 仓库地址</label>
              <div className="m3-source-field-actions">
                <Input {...composingProps} id="nb-repo-url" value={repo} placeholder="https://github.com/nmslib/hnswlib" onChange={(event) => setRepo(event.target.value)} disabled={busy} />
                <Button type="submit" disabled={blocked || !repo.trim()}>添加</Button>
              </div>
            </form>
            {feedback}
            <div className="grid gap-2">
              <p className="m3-control-text font-medium">MO 已分析的仓库</p>
              <Input aria-label="搜索已分析的仓库" value={repoQuery} onChange={(event) => setRepoQuery(event.target.value)} placeholder="按仓库名或任务名搜索" />
              <QueryState isLoading={repoOptions.isLoading || repoOptions.isPlaceholderData} isError={repoOptions.isError}
                isNoMatch={repoOptions.isSuccess && repoOptions.data.length === 0} onRetry={() => void repoOptions.refetch()}>
                <ul className="mo-nb-pick-list">
                  {(repoOptions.data ?? []).map((option) => (
                    <li key={option.repo_url}>
                      <button type="button" disabled={blocked || repoOptions.isPlaceholderData}
                        onClick={() => void importSource({ kind: 'repo', url: option.repo_url, task_id: option.task_id })}>
                        <FolderGit2 className="size-4 shrink-0" aria-hidden="true" />
                        <span className="min-w-0 [overflow-wrap:anywhere]">
                          <b>{option.repo_name}</b>
                          <small>{option.has_call_paths ? '含调用路径与代码片段' : '含仓库卡片'} · 来自「{option.task_title}」 · {relativeTime(option.analyzed_at)}</small>
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </QueryState>
            </div>
          </div>
        ) : null}
        {mode === 'task' ? (
          <div className="grid gap-3">
            <label className="grid gap-2 m3-control-text">
              搜索研究任务
              <div className="mo-nb-search"><Search className="size-4" aria-hidden="true" />
                <input placeholder="输入主题，例如：hnswlib" value={taskQuery} onChange={(event) => setTaskQuery(event.target.value)} />
              </div>
            </label>
            {feedback}
            <QueryState isLoading={taskOptions.isLoading || taskOptions.isPlaceholderData} isError={taskOptions.isError}
              isNoMatch={taskOptions.isSuccess && taskOptions.data.length === 0} onRetry={() => void taskOptions.refetch()}>
              <ul className="mo-nb-pick-list" aria-label="研究任务">
                {(taskOptions.data ?? []).map((option) => (
                  <li key={option.task_id}>
                    <button type="button" disabled={blocked || taskOptions.isPlaceholderData}
                      onClick={() => void importSource({ kind: 'task', task_id: option.task_id })}>
                      <ScrollText className="size-4 shrink-0" aria-hidden="true" />
                      <span className="min-w-0 [overflow-wrap:anywhere]">
                        <b>{option.title}</b>
                        <small>{taskStatusLabel(option.status)}{option.has_report ? ' · 有报告' : ''} · 更新于 {relativeTime(option.updated_at)}</small>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            </QueryState>
          </div>
        ) : null}
        {mode === 'paper' ? (
          <form className="grid gap-3" onSubmit={formSubmit(paper.trim() ? { kind: 'paper', url: paper.trim() } : null)}>
            <label className="grid gap-2 m3-control-text">论文地址
              <Input {...composingProps} placeholder="1603.09320 或 https://arxiv.org/abs/1603.09320" value={paper} onChange={(event) => setPaper(event.target.value)} disabled={busy} />
            </label>
            <p className="m3-control-text text-m3-on-surface-variant">有全文时按页导入，回答会标出页码。仅取得摘要时，来源会标记「仅摘要」。</p>
            {feedback}
            <Button type="submit" className="justify-self-end" disabled={blocked || !paper.trim()}>添加论文</Button>
          </form>
        ) : null}
        {mode === 'url' ? (
          <form className="grid gap-3" onSubmit={formSubmit(url.trim() ? { kind: 'url', url: url.trim() } : null)}>
            <label className="grid gap-2 m3-control-text">网页地址
              <Input {...composingProps} placeholder="https://…" value={url} onChange={(event) => setUrl(event.target.value)} disabled={busy} />
            </label>
            <p className="m3-control-text text-m3-on-surface-variant">支持 3 MB 以内的公开网页。网页无法访问时，可以粘贴正文。</p>
            {feedback}
            <Button type="submit" className="justify-self-end" disabled={blocked || !url.trim()}>添加网页</Button>
          </form>
        ) : null}
        {mode === 'text' ? (
          <form className="grid gap-3" onSubmit={formSubmit(text.trim() ? { kind: 'text', text, title: title.trim() || undefined } : null)}>
            <label className="grid gap-2 m3-control-text">标题（可选）
              <Input {...composingProps} value={title} onChange={(event) => setTitle(event.target.value)} disabled={busy} />
            </label>
            <Textarea aria-label="粘贴文本" placeholder="粘贴正文…" rows={8} value={text} onChange={(event) => setText(event.target.value)} disabled={busy} />
            {feedback}
            <Button type="submit" className="justify-self-end" disabled={blocked || !text.trim()}>添加文本</Button>
          </form>
        ) : null}
        {mode === 'file' ? (
          <div className="grid gap-3">
            <Button type="button" variant="outline" disabled={blocked} onClick={() => filePicker.current?.click()}
              onDragOver={(event) => event.preventDefault()} onDrop={(event) => {
                event.preventDefault()
                pickedFile(event.dataTransfer.files?.[0])
              }}>
              <FileUp aria-hidden="true" />选择或拖入文件（≤ 15 MB）
            </Button>
            <input ref={filePicker} type="file" className="hidden" aria-label="选择文件" accept=".pdf,.docx,.md,.markdown,.txt,.csv,.json,.rst,.html"
              onChange={(event) => {
                pickedFile(event.target.files?.[0])
                event.target.value = ''
              }} />
            {file ? <p className="m3-control-text [overflow-wrap:anywhere]">{file.name}</p> : null}
            {feedback}
            <Button type="button" className="justify-self-end" disabled={blocked || !file} onClick={() => { if (file) void importSource(file) }}>上传文件</Button>
          </div>
        ) : null}
        {busy ? <ActionFeedback state="pending" title="正在添加来源" /> : null}
      </DialogContent>
    </Dialog>
  )
}
