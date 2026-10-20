import {
  ArrowLeft,
  BookOpen,
  ChevronRight,
  ClipboardCheck,
  Download,
  FilePlus2,
  FileSearch,
  LoaderCircle,
  NotebookPen,
  PanelRightClose,
  Pencil,
  Plus,
  Printer,
  Repeat2,
  Settings2,
  Sparkles,
  Trash2,
  TriangleAlert,
} from 'lucide-react'
import { useState } from 'react'

import {
  downloadFile,
  exportNotePath,
  notebookErrorText,
  useCreateNote,
  useDeleteNote,
  useNoteToSource,
  useStartStudio,
  useUpdateNote,
} from '@/api/notebooks'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import type { NotebookNote, StudioKind } from '@/types/notebook'

import { CallPathGraph } from './CallPathGraph'
import { GlossaryView } from './GlossaryView'
import { NotebookMarkdown } from './NotebookMarkdown'
import { relativeTime } from './notebookText'
import { QuizView } from './QuizView'
import { STAGE_LABEL, STAGE_ORDER, STUDIO_KINDS, STUDIO_LABEL } from './studioKinds'
import type { ChunkIndex } from './useChunkIndex'

const STUDIO_READABLE = { disclosure: 'document' } as const

export type ResearchAction = 'review' | 'scout' | 'create_task' | 'export'

export interface StudioPanelProps {
  notebookId: string
  notes: NotebookNote[]
  enabledSources: number
  chunks: ChunkIndex
  busy?: boolean
  onAsk: (question: string) => void
  onOpenRef: (ref: string) => void
  onEvidence: (evidenceId: string) => void
  onResearch: (action: ResearchAction) => void
  onOpenSettings: () => void
  onCollapse?: () => void
  openNoteId: string | null
  setOpenNoteId: (id: string | null) => void
}

export function StudioPanel(props: StudioPanelProps) {
  const { notebookId, notes, openNoteId, setOpenNoteId } = props
  const open = notes.find((note) => note.id === openNoteId) ?? null
  if (open) {
    return <NoteViewer {...props} note={open} onBack={() => setOpenNoteId(null)} />
  }
  return <StudioHome {...props} notebookId={notebookId} />
}

function StudioHome({ notebookId, notes, enabledSources, onResearch, onOpenSettings, onCollapse, setOpenNoteId, busy }: StudioPanelProps) {
  const start = useStartStudio()
  const createNote = useCreateNote()
  const [customizing, setCustomizing] = useState<StudioKind | null>(null)
  const [focus, setFocus] = useState('')
  const run = (kind: StudioKind, extra?: string) => {
    start.mutate({ notebookId, kind, focus: extra }, { onSuccess: (note) => setOpenNoteId(note.id) })
    setCustomizing(null)
    setFocus('')
  }
  return (
    <section aria-label="Studio" className="mo-nb-col mo-nb-studio">
      <header className="mo-nb-col-head">
        <h2>Studio</h2>
        <button type="button" className="mo-icon-btn ml-auto" aria-label="学习目标与对话设置" title="学习目标与对话设置" onClick={onOpenSettings}>
          <Settings2 className="size-4" aria-hidden="true" />
        </button>
        {onCollapse ? (
          <button type="button" className="mo-icon-btn" aria-label="收起 Studio" onClick={onCollapse}>
            <PanelRightClose className="size-4" aria-hidden="true" />
          </button>
        ) : null}
      </header>
      <div className="mo-nb-col-body">
        <p className="mo-nb-section-label">学懂仓库 <span>基于勾选的 {enabledSources} 个来源</span></p>
        <div className="mo-studio-tiles">
          {STUDIO_KINDS.map((item) => (
            <div key={item.kind} className={`mo-studio-tile tone-${item.tone}`}>
              <button
                type="button"
                className="mo-studio-tile-main"
                disabled={enabledSources === 0 || start.isPending}
                onClick={() => run(item.kind)}
                aria-label={`生成${item.label}`}
              >
                <b>{item.label}</b>
                <small>{item.hint}</small>
              </button>
              <button
                type="button"
                className="mo-studio-tile-more"
                aria-label={`定制${item.label}`}
                disabled={enabledSources === 0}
                onClick={() => setCustomizing(customizing === item.kind ? null : item.kind)}
              >
                <ChevronRight className="size-3.5" aria-hidden="true" />
              </button>
            </div>
          ))}
        </div>
        {customizing ? (
          <form
            className="mo-studio-custom"
            onSubmit={(event) => {
              event.preventDefault()
              run(customizing, focus)
            }}
          >
            <p className="font-medium">定制「{STUDIO_LABEL[customizing]}」</p>
            <Textarea
              rows={2}
              autoFocus
              value={focus}
              placeholder="这一份重点讲什么？例如：只讲训练时的标签分配；面向完全不懂检测的同学"
              onChange={(event) => setFocus(event.target.value)}
            />
            <p className="mo-nb-muted text-xs">
              还会使用笔记本的学习目标、水平和重点模块。
              <button type="button" className="mo-link" onClick={onOpenSettings}>修改学习目标</button>
            </p>
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="ghost" onClick={() => setCustomizing(null)}>取消</Button>
              <Button type="submit" size="sm"><Sparkles aria-hidden="true" />生成</Button>
            </div>
          </form>
        ) : null}
        {start.isError ? <p role="alert" className="px-1 text-xs text-[var(--mo-danger)]">{notebookErrorText(start.error, '无法开始生成。')}</p> : null}
        {enabledSources === 0 ? <p className="mo-nb-muted px-1 text-xs">先在左栏添加并勾选来源（推荐一个代码仓库）。</p> : null}

        <p className="mo-nb-section-label mt-4">研究操作</p>
        <div className="mo-studio-actions">
          <button type="button" disabled={busy} onClick={() => onResearch('review')}><ClipboardCheck className="size-4" aria-hidden="true" />报告审阅</button>
          <button type="button" disabled={busy} onClick={() => onResearch('scout')}><FileSearch className="size-4" aria-hidden="true" />补证据</button>
          <button type="button" disabled={busy} onClick={() => onResearch('create_task')}><FilePlus2 className="size-4" aria-hidden="true" />新建研究任务</button>
          <button type="button" onClick={() => onResearch('export')}><Download className="size-4" aria-hidden="true" />导出</button>
        </div>

        <p className="mo-nb-section-label mt-4">产出与笔记 <span>{notes.length}</span></p>
        {notes.length === 0 ? (
          <p className="mo-nb-studio-empty">Studio 产出和笔记会保存在这里。点上方磁贴生成学习材料，或在回答下点「存为笔记」。</p>
        ) : null}
        <ul className="mo-studio-list">
          {notes.map((note) => (
            <li key={note.id}>
              <button type="button" onClick={() => setOpenNoteId(note.id)} className={note.status === 'generating' ? 'is-generating' : ''}>
                <span className="mo-studio-list-icon">
                  {note.status === 'generating' ? <LoaderCircle className="size-4 animate-spin" aria-hidden="true" /> : note.origin === 'studio' ? <BookOpen className="size-4" aria-hidden="true" /> : <NotebookPen className="size-4" aria-hidden="true" />}
                </span>
                <span className="min-w-0 flex-1">
                  <b className="truncate">{note.title}</b>
                  <small>
                    {note.status === 'generating'
                      ? `生成中 · ${note.meta?.stage_label ?? STAGE_LABEL[note.meta?.stage ?? 'collecting']}`
                      : note.status === 'failed'
                        ? '生成失败'
                        : `${note.origin === 'studio' ? STUDIO_LABEL[note.kind ?? ''] ?? 'Studio' : note.origin === 'message' ? '来自对话' : '笔记'}${note.meta?.source_count ? ` · ${note.meta.source_count} 个来源` : ''} · ${relativeTime(note.updated_at)}`}
                  </small>
                </span>
                {note.meta?.quality?.warning ? <TriangleAlert className="size-3.5 shrink-0 text-[var(--mo-warning)]" aria-label="引用不足" /> : null}
              </button>
            </li>
          ))}
        </ul>
      </div>
      <div className="mo-studio-foot">
        <Button
          type="button"
          size="sm"
          className="rounded-full"
          disabled={createNote.isPending}
          onClick={() =>
            createNote.mutate(
              { notebookId, payload: { title: '新笔记', content: '在这里记录你的理解…', origin: 'manual' } },
              { onSuccess: (note) => setOpenNoteId(note.id) },
            )
          }
        >
          <Plus aria-hidden="true" />添加笔记
        </Button>
      </div>
    </section>
  )
}

function StageStepper({ note }: { note: NotebookNote }) {
  const current = STAGE_ORDER.indexOf((note.meta?.stage ?? 'collecting') as (typeof STAGE_ORDER)[number])
  return (
    <div className="mo-stage" role="status" aria-label={`正在生成：${note.meta?.stage_label ?? ''}`}>
      <ol>
        {STAGE_ORDER.map((stage, index) => (
          <li key={stage} className={index < current ? 'is-done' : index === current ? 'is-active' : ''}>
            <span>{index < current ? '✓' : index + 1}</span>
            {STAGE_LABEL[stage]}
          </li>
        ))}
      </ol>
      <div className="mo-stage-skeleton" aria-hidden="true"><i /><i /><i /><i /></div>
      <p className="mo-nb-muted text-xs">可以继续对话，生成完成后会自动显示。</p>
    </div>
  )
}

function NoteViewer({
  notebookId,
  note,
  chunks,
  onAsk,
  onOpenRef,
  onEvidence,
  onBack,
}: StudioPanelProps & { note: NotebookNote; onBack: () => void }) {
  const [editing, setEditing] = useState(false)
  const [title, setTitle] = useState(note.title)
  const [content, setContent] = useState(note.content)
  const update = useUpdateNote()
  const remove = useDeleteNote()
  const toSource = useNoteToSource()
  const start = useStartStudio()
  const [exportError, setExportError] = useState<string | null>(null)
  const editable = note.origin !== 'studio'
  const exportAs = async (format: 'md' | 'docx') => {
    setExportError(null)
    try {
      await downloadFile(exportNotePath(notebookId, note.id, format), `${note.title}.${format}`)
    } catch (error) {
      setExportError(notebookErrorText(error, '导出失败。'))
    }
  }
  return (
    <section aria-label={`笔记：${note.title}`} className="mo-nb-col mo-nb-studio mo-nb-note-open">
      <header className="mo-nb-col-head">
        <button type="button" className="mo-icon-btn" aria-label="返回 Studio" onClick={onBack}>
          <ArrowLeft className="size-4" aria-hidden="true" />
        </button>
        <h2 className="truncate" title={note.title}>{note.title}</h2>
      </header>
      <div className="mo-note-toolbar">
        {editable && !editing ? <button type="button" onClick={() => setEditing(true)}><Pencil className="size-3.5" aria-hidden="true" />编辑</button> : null}
        {note.status === 'ready' ? (
          <button type="button" disabled={toSource.isPending || toSource.isSuccess} onClick={() => toSource.mutate({ notebookId, noteId: note.id })}>
            <Repeat2 className="size-3.5" aria-hidden="true" />{toSource.isSuccess ? '已转为来源' : '转为来源'}
          </button>
        ) : null}
        {note.status === 'ready' ? <button type="button" onClick={() => void exportAs('md')}><Download className="size-3.5" aria-hidden="true" />MD</button> : null}
        {note.status === 'ready' ? <button type="button" onClick={() => void exportAs('docx')}><Download className="size-3.5" aria-hidden="true" />DOCX</button> : null}
        {note.status === 'ready' ? (
          <button
            type="button"
            onClick={() => {
              document.body.classList.add('mo-printing')
              window.print()
              document.body.classList.remove('mo-printing')
            }}
          >
            <Printer className="size-3.5" aria-hidden="true" />打印/PDF
          </button>
        ) : null}
        {note.status === 'failed' && note.kind ? (
          <button type="button" onClick={() => start.mutate({ notebookId, kind: note.kind!, focus: note.meta?.focus })}>
            <Repeat2 className="size-3.5" aria-hidden="true" />重新生成
          </button>
        ) : null}
        <button type="button" className="mo-danger-text ml-auto" onClick={() => remove.mutate({ notebookId, noteId: note.id }, { onSuccess: onBack })}>
          <Trash2 className="size-3.5" aria-hidden="true" />删除
        </button>
      </div>
      {exportError ? <p role="alert" className="px-4 text-xs text-[var(--mo-danger)]">{exportError}</p> : null}
      <div className="mo-nb-col-body mo-print-target">
        {note.status === 'generating' ? <StageStepper note={note} /> : null}
        {note.status === 'failed' ? <p className="mo-note-warning" role="alert">{note.meta?.error ?? '生成失败，请重试。'}</p> : null}
        {note.meta?.quality?.warning ? (
          <p className="mo-note-warning"><TriangleAlert className="size-3.5" aria-hidden="true" />{note.meta.quality.warning}</p>
        ) : null}
        {note.meta?.focus ? <p className="mo-nb-muted px-1 pb-2 text-xs">定制：{note.meta.focus}</p> : null}
        {editing ? (
          <form
            className="grid gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              update.mutate({ notebookId, noteId: note.id, title, content }, { onSuccess: () => setEditing(false) })
            }}
          >
            <input className="mo-quiz-input" aria-label="笔记标题" value={title} onChange={(e) => setTitle(e.target.value)} />
            <Textarea aria-label="笔记内容" rows={14} value={content} onChange={(e) => setContent(e.target.value)} />
            <div className="flex justify-end gap-2">
              <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(false)}>取消</Button>
              <Button type="submit" size="sm" disabled={update.isPending}>保存</Button>
            </div>
          </form>
        ) : null}
        {!editing && note.status === 'ready' && note.kind === 'call_paths' && note.meta?.graph?.paths?.length ? (
          <CallPathGraph graph={note.meta.graph} onAsk={onAsk} onOpenRef={onOpenRef} />
        ) : null}
        {!editing && note.status === 'ready' && note.kind === 'quiz' && note.meta?.quiz?.length ? (
          <QuizView note={note} chunks={chunks} onOpenRef={onOpenRef} />
        ) : null}
        {!editing && note.status === 'ready' && note.kind === 'glossary' ? (
          <>
            <div className="mo-print-hide">
              <GlossaryView note={note} chunks={chunks} onOpenRef={onOpenRef} onEvidence={onEvidence} />
            </div>
            {/* Printing a deck makes no sense: print/PDF gets the full table instead. */}
            <div className="mo-print-only">
              <NotebookMarkdown content={note.content} evidenceIds={note.evidence_ids} chunks={chunks} className="mo-note-body" />
            </div>
          </>
        ) : null}
        {!editing && note.status === 'ready' && note.kind !== 'quiz' && note.kind !== 'glossary' ? (
          <NotebookMarkdown
            content={note.content}
            evidenceIds={note.evidence_ids}
            chunks={chunks}
            onSourceRef={onOpenRef}
            onEvidence={onEvidence}
            className="mo-note-body"
            readable={note.origin === 'studio' ? STUDIO_READABLE : true}
          />
        ) : null}
      </div>
    </section>
  )
}
