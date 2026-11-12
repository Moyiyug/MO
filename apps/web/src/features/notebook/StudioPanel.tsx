import {
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronRight,
  ClipboardCheck,
  Download,
  FilePlus2,
  FileSearch,
  FlaskConical,
  MoreVertical,
  NotebookPen,
  PanelRightClose,
  Pencil,
  Plus,
  Printer,
  Repeat2,
  Sparkles,
  Square,
  Trash2,
  TriangleAlert,
  Wand2,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import {
  downloadFile,
  exportNotePath,
  notebookErrorText,
  useCreateNote,
  useDeleteNote,
  useNoteToSource,
  useNotebookRunBlocked,
  useStartStudio,
  useUpdateNote,
} from '@/api/notebooks'
import { Button } from '@/components/ui/button'
import { BrandLoader, PhaseText, Skeleton } from '@/components/ui/loading'
import { Menu } from '@/components/ui/menu'
import { Textarea } from '@/components/ui/textarea'
import type { NotebookNote, StudioIntent, StudioKind } from '@/types/notebook'

import { CallPathView } from './callpath/CallPathView'
import { GlossaryView } from './GlossaryView'
import { NotebookMarkdown } from './NotebookMarkdown'
import { relativeTime } from './notebookText'
import { QuizView } from './QuizView'
import { STAGE_LABEL, STAGE_ORDER, STUDIO_BY_KIND, STUDIO_KINDS, STUDIO_LABEL } from './studioKinds'
import type { ChunkIndex } from './useChunkIndex'

const STUDIO_READABLE = { disclosure: 'document' } as const

function NoteTitleRename({
  title,
  pending,
  onSave,
  onCancel,
}: {
  title: string
  pending?: boolean
  onSave: (next: string) => void
  onCancel: () => void
}) {
  const [value, setValue] = useState(title)
  const inputRef = useRef<HTMLInputElement>(null)
  const settled = useRef(false)
  useEffect(() => {
    inputRef.current?.focus()
    inputRef.current?.select()
  }, [])
  const finish = (save: boolean) => {
    if (settled.current) return
    settled.current = true
    const next = value.trim()
    if (!save || !next || next === title) {
      onCancel()
      return
    }
    onSave(next)
  }
  return (
    <input
      ref={inputRef}
      className="mo-note-rename"
      aria-label="笔记标题"
      value={value}
      disabled={pending}
      onClick={(event) => event.stopPropagation()}
      onDoubleClick={(event) => event.stopPropagation()}
      onChange={(event) => setValue(event.target.value)}
      onBlur={() => finish(true)}
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          event.preventDefault()
          finish(true)
        } else if (event.key === 'Escape') {
          event.preventDefault()
          finish(false)
        }
      }}
    />
  )
}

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
  onAddSource?: () => void
  onCollapse?: () => void
  openNoteId: string | null
  setOpenNoteId: (id: string | null) => void
}

const FRESH_MS = 12_000
/** A note that finished in the last few seconds gets the M8 entrance (height + tone glow). */
function isFresh(note: NotebookNote): boolean {
  if (note.status !== 'ready' || note.origin !== 'studio') return false
  const at = Date.parse(note.updated_at)
  return Number.isFinite(at) && Date.now() - at < FRESH_MS
}

function stageText(note: NotebookNote): string {
  return note.meta?.stage_label ?? STAGE_LABEL[note.meta?.stage ?? 'collecting'] ?? '生成中'
}

export function StudioPanel(props: StudioPanelProps) {
  const { notebookId, notes, openNoteId, setOpenNoteId } = props
  const open = notes.find((note) => note.id === openNoteId) ?? null
  if (open) {
    return <NoteViewer key={open.id} {...props} note={open} onBack={() => setOpenNoteId(null)} />
  }
  return <StudioHome {...props} notebookId={notebookId} />
}

function StudioHome({ notebookId, notes, enabledSources, onResearch, onOpenSettings, onCollapse, setOpenNoteId, busy }: StudioPanelProps) {
  const start = useStartStudio()
  const runBlocked = useNotebookRunBlocked(notebookId)
  const createNote = useCreateNote()
  const remove = useDeleteNote()
  const update = useUpdateNote()
  const [customizing, setCustomizing] = useState<StudioKind | null>(null)
  const [renamingId, setRenamingId] = useState<string | null>(null)
  const openTimer = useRef<number | null>(null)
  useEffect(() => () => {
    if (openTimer.current !== null) window.clearTimeout(openTimer.current)
  }, [])
  const [focus, setFocus] = useState('')
  const [intent, setIntent] = useState<StudioIntent | ''>('')
  const run = (kind: StudioKind, extra?: string, selectedIntent?: StudioIntent) => {
    if (runBlocked) return
    // Stay on the Studio home: the tile sweeps and a skeleton row appears; the finished output lands in the list (M8).
    start.mutate({ notebookId, kind, focus: extra, intent: selectedIntent })
    setCustomizing(null)
    setFocus('')
    setIntent('')
  }
  const generating = new Map<string, NotebookNote>()
  for (const note of notes) if (note.status === 'generating' && note.kind) generating.set(note.kind, note)
  const noSources = enabledSources === 0
  return (
    <section aria-label="Studio" className="mo-nb-col mo-nb-studio">
      <header className="mo-nb-col-head">
        <h2>Studio</h2>
        {onCollapse ? (
          <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon ml-auto" aria-label="收起 Studio" data-tip="收起" data-tip-side="bottom" onClick={onCollapse}>
            <PanelRightClose aria-hidden="true" />
          </button>
        ) : null}
      </header>
      <div className="mo-nb-col-body mo-studio-body">
        <div className={`mo-studio-tiles ${noSources ? 'is-disabled' : ''}`}>
          {STUDIO_KINDS.map((item) => {
            const running = generating.get(item.kind)
            const pending = start.isPending && start.variables?.kind === item.kind
            const active = Boolean(running) || pending
            return (
              <div
                key={item.kind}
                className={`mo-studio-tile tone-${item.tone} ${active ? 'is-generating' : ''} ${customizing === item.kind ? 'is-customizing' : ''}`}
                data-tip={noSources ? '先添加来源' : item.hint}
              >
                <button
                  type="button"
                  className="mo-studio-tile-main"
                  disabled={noSources || active || runBlocked}
                  onClick={() => run(item.kind)}
                  aria-label={`生成${item.label}`}
                >
                  {active ? <BrandLoader size={20} label="正在生成" className="mo-studio-tile-icon is-loader" /> : <item.Icon className="mo-studio-tile-icon" aria-hidden="true" />}
                  <b>{item.label}</b>
                  {active ? <small className="mo-studio-tile-phase">{running ? stageText(running) : '准备中'}…</small> : null}
                </button>
                <span className="mo-studio-sweep" aria-hidden="true" />
                <button
                  type="button"
                  className="mo-studio-tile-more"
                  aria-label={`定制${item.label}`}
                  aria-expanded={customizing === item.kind}
                  disabled={noSources || active}
                  onClick={() => {
                    setCustomizing(customizing === item.kind ? null : item.kind)
                    setIntent('')
                  }}
                >
                  <Pencil aria-hidden="true" />
                </button>
              </div>
            )
          })}
        </div>
        {noSources ? (
          <p className="mo-studio-hint">
            先添加来源，再生成学习材料。
          </p>
        ) : null}
        {customizing ? (
          <form
            className="mo-studio-custom"
            onSubmit={(event) => {
              event.preventDefault()
              run(customizing, focus, intent || undefined)
            }}
          >
            <p className="mo-studio-custom-title">
              <Wand2 aria-hidden="true" />定制「{STUDIO_LABEL[customizing]}」
            </p>
            <Textarea
              rows={2}
              autoFocus
              value={focus}
              placeholder="这一份重点讲什么？例如：只讲训练时的标签分配；面向完全不懂检测的同学"
              onChange={(event) => setFocus(event.target.value)}
            />
            {customizing === 'study_guide' || customizing === 'principles' ? (
              <label className="flex items-center gap-2">
                组织方式
                <select
                  className="mo-quiz-input min-w-0"
                  value={intent}
                  onChange={(event) => setIntent(event.target.value as StudioIntent | '')}
                >
                  <option value="">按来源和方案选择</option>
                  <option value="experiment">解释实验</option>
                  <option value="repository">阅读仓库</option>
                </select>
              </label>
            ) : null}
            <div className="mo-studio-custom-foot">
              <button type="button" className="ui-btn ui-btn--link" onClick={onOpenSettings}>修改学习目标</button>
              <span className="flex-1" />
              <Button type="button" size="sm" variant="ghost" onClick={() => setCustomizing(null)}>取消</Button>
              <Button type="submit" size="sm"><Sparkles aria-hidden="true" />生成</Button>
            </div>
          </form>
        ) : null}
        {start.isError ? <p role="alert" className="mo-studio-error">{notebookErrorText(start.error, '无法开始生成。')}</p> : null}

        <div className="mo-studio-actions">
          <Menu
            label="研究操作"
            align="start"
            items={[
              { key: 'review', label: '报告审阅', icon: <ClipboardCheck aria-hidden="true" />, disabled: busy, onSelect: () => onResearch('review') },
              { key: 'scout', label: '补证据', icon: <FileSearch aria-hidden="true" />, disabled: busy, onSelect: () => onResearch('scout') },
              { key: 'create_task', label: '新建研究任务', icon: <FilePlus2 aria-hidden="true" />, disabled: busy, onSelect: () => onResearch('create_task') },
            ]}
            trigger={(props) => (
              <button type="button" className="ui-chip" {...props}>
                <FlaskConical aria-hidden="true" />研究操作<ChevronDown aria-hidden="true" />
              </button>
            )}
          />
          <button type="button" className="ui-chip" onClick={() => onResearch('export')}>
            <Download aria-hidden="true" />导出
          </button>
        </div>

        <div className="mo-studio-divider" />
        {notes.length === 0 ? (
          <div className="mo-studio-empty">
            <Sparkles aria-hidden="true" />
            <p><b>Studio 产出会保存在这里</b></p>
            <p>点上方磁贴生成学习材料，或在回答下点「存为笔记」。</p>
          </div>
        ) : (
          <p className="mo-studio-list-label">产出与笔记 <span>{notes.length}</span></p>
        )}
        {update.isError ? <p role="alert" className="mo-studio-error">{notebookErrorText(update.error, '标题没有保存。')}</p> : null}
        <ul className="mo-studio-list">
          {notes.map((note) => {
            const kind = note.kind ? STUDIO_BY_KIND[note.kind] : undefined
            const Icon = kind?.Icon ?? NotebookPen
            const tone = note.origin === 'studio' && kind ? `tone-${kind.tone}` : 'tone-note'
            const isGenerating = note.status === 'generating'
            const renaming = renamingId === note.id
            const cancelOpen = () => {
              if (openTimer.current === null) return
              window.clearTimeout(openTimer.current)
              openTimer.current = null
            }
            const rowBody = (
              <>
                <span className="mo-studio-list-icon">
                  {isGenerating ? <BrandLoader size={18} label="正在生成" /> : <Icon className="mo-studio-list-glyph" aria-hidden="true" />}
                </span>
                <span className="min-w-0 flex-1">
                  {renaming ? (
                    <NoteTitleRename
                      title={note.title}
                      pending={update.isPending}
                      onCancel={() => setRenamingId(null)}
                      onSave={(title) => {
                        update.mutate(
                          { notebookId, noteId: note.id, title },
                          { onSuccess: () => setRenamingId((current) => (current === note.id ? null : current)) },
                        )
                      }}
                    />
                  ) : (
                    <b
                      key={isGenerating ? 'title-gen' : 'title-done'}
                      data-note-title=""
                      className="truncate"
                      onDoubleClick={(event) => {
                        event.preventDefault()
                        event.stopPropagation()
                        if (isGenerating) return
                        cancelOpen()
                        setRenamingId(note.id)
                      }}
                    >
                      {isGenerating ? `正在生成${STUDIO_LABEL[note.kind ?? ''] ?? ''}…` : note.title}
                    </b>
                  )}
                  <small key={isGenerating ? 'meta-gen' : 'meta-done'}>
                    {isGenerating
                      ? `${stageText(note)}${note.meta?.source_count ? ` · 基于 ${note.meta.source_count} 个来源` : ''}`
                      : note.status === 'failed'
                        ? '生成失败 · 点开重试'
                        : `${note.origin === 'studio' ? STUDIO_LABEL[note.kind ?? ''] ?? 'Studio' : note.origin === 'message' ? '来自对话' : '笔记'}${note.meta?.source_count ? ` · ${note.meta.source_count} 个来源` : ''} · ${relativeTime(note.updated_at)}`}
                  </small>
                </span>
                {note.meta?.quality?.warning ? <TriangleAlert className="mo-studio-warn" aria-label="引用不足" /> : null}
                {note.status === 'failed' ? <span className="ui-dot mo-studio-fail" aria-label="生成失败" /> : null}
              </>
            )
            return (
              <li key={note.id} className={`${tone} ${isGenerating ? 'is-generating' : ''} ${isFresh(note) ? 'is-fresh' : ''}`}>
                {renaming ? (
                  <div className="mo-studio-row">{rowBody}</div>
                ) : (
                  <button
                    type="button"
                    className="mo-studio-row"
                    onClick={(event) => {
                      const onTitle = Boolean((event.target as HTMLElement).closest('[data-note-title]'))
                      if (onTitle && !isGenerating) {
                        cancelOpen()
                        openTimer.current = window.setTimeout(() => {
                          openTimer.current = null
                          setOpenNoteId(note.id)
                        }, 280)
                        return
                      }
                      cancelOpen()
                      setOpenNoteId(note.id)
                    }}
                  >
                    {rowBody}
                  </button>
                )}
                {isGenerating ? (
                  <button
                    type="button"
                    className="ui-btn ui-btn--ghost ui-btn--icon mo-studio-stop"
                    aria-label={`停止生成${STUDIO_LABEL[note.kind ?? ''] ?? ''}`}
                    data-tip="停止并丢弃"
                    onClick={() => remove.mutate({ notebookId, noteId: note.id })}
                  >
                    <Square aria-hidden="true" />
                  </button>
                ) : (
                  <Menu
                    label={`${note.title} 的操作`}
                    className="mo-studio-rowmenu"
                    items={[
                      {
                        key: 'delete',
                        label: '删除',
                        icon: <Trash2 aria-hidden="true" />,
                        danger: true,
                        confirm: { text: `删除「${note.title}」？`, confirmLabel: '删除' },
                        onSelect: () => remove.mutate({ notebookId, noteId: note.id }),
                      },
                    ]}
                    trigger={(props) => (
                      <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon mo-hover-reveal" aria-label={`更多操作 ${note.title}`} {...props}>
                        <MoreVertical aria-hidden="true" />
                      </button>
                    )}
                  />
                )}
              </li>
            )
          })}
          {start.isPending ? (
            <li className="is-generating is-pending" aria-hidden="true">
              <div className="mo-studio-row"><Skeleton shape="row" className="flex-1" /></div>
            </li>
          ) : null}
        </ul>
      </div>
      <div className="mo-studio-foot">
        <Button
          type="button"
          variant="ink"
          disabled={createNote.isPending}
          onClick={() =>
            createNote.mutate(
              { notebookId, payload: { title: '新笔记', origin: 'manual' } },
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
          <li key={stage} className={index < current ? 'is-done' : index === current ? 'is-current' : ''}>
            <span>{index < current ? <Check aria-hidden="true" /> : index + 1}</span>
            {STAGE_LABEL[stage]}
          </li>
        ))}
      </ol>
      <PhaseText className="mo-thinking" text={`${stageText(note)}…`} leading={<BrandLoader size={24} label="MO 正在生成" className="mo-thinking-mark" />} />
      <Skeleton shape="doc" />
      <p className="mo-studio-hint">可以继续对话，生成完成后会自动显示。</p>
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
  const [renaming, setRenaming] = useState(false)
  // Hand-written and saved-from-chat notes are editable; Studio outputs are generated and stay read-only.
  const editable = note.origin !== 'studio' && note.status === 'ready'
  const [editing, setEditing] = useState(editable && !note.content?.trim())
  const [draft, setDraft] = useState(note.content ?? '')
  const update = useUpdateNote()
  const remove = useDeleteNote()
  const toSource = useNoteToSource()
  const start = useStartStudio()
  const runBlocked = useNotebookRunBlocked(notebookId)
  const [exportError, setExportError] = useState<string | null>(null)
  const [exportState, setExportState] = useState<'idle' | 'busy' | 'done'>('idle')
  const kindInfo = note.origin === 'studio' && note.kind ? STUDIO_BY_KIND[note.kind] : undefined
  const KindIcon = kindInfo?.Icon ?? NotebookPen
  const exportAs = async (format: 'md' | 'docx') => {
    setExportError(null)
    setExportState('busy')
    try {
      await downloadFile(exportNotePath(notebookId, note.id, format), `${note.title}.${format}`)
      setExportState('done')
      globalThis.setTimeout(() => setExportState('idle'), 1200)
    } catch (error) {
      setExportState('idle')
      setExportError(notebookErrorText(error, '导出失败。'))
    }
  }
  return (
    <section aria-label={`笔记：${note.title}`} className={`mo-nb-col mo-nb-studio mo-nb-note-open tone-${kindInfo?.tone ?? 'note'}`}>
      <header className="mo-nb-col-head mo-note-head">
        <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label="返回 Studio" onClick={onBack}>
          <ArrowLeft aria-hidden="true" />
        </button>
        <div className="mo-note-crumb">
          <span><KindIcon aria-hidden="true" />Studio<ChevronRight aria-hidden="true" />{kindInfo?.label ?? (note.origin === 'message' ? '来自对话' : '笔记')}</span>
          {renaming ? (
            <NoteTitleRename
              title={note.title}
              pending={update.isPending}
              onCancel={() => setRenaming(false)}
              onSave={(title) => {
                update.mutate(
                  { notebookId, noteId: note.id, title },
                  { onSuccess: () => setRenaming(false) },
                )
              }}
            />
          ) : (
            <h2
              className="truncate"
              title={note.title}
              onDoubleClick={() => {
                if (note.status === 'generating') return
                setRenaming(true)
              }}
            >
              {note.title}
            </h2>
          )}
        </div>
        <Menu
          label="笔记操作"
          items={[
            ...(editable && !editing ? [{ key: 'edit', label: '编辑内容', icon: <Pencil aria-hidden="true" />, onSelect: () => { setDraft(note.content ?? ''); setEditing(true) } }] : []),
            ...(note.status === 'failed' && note.kind ? [{ key: 'retry', label: '按当前设置重新生成', icon: <Repeat2 aria-hidden="true" />, disabled: runBlocked, onSelect: () => { if (!runBlocked) start.mutate({ notebookId, kind: note.kind!, focus: note.meta?.focus, intent: note.meta?.intent }) } }] : []),
            {
              key: 'delete',
              label: '删除',
              icon: <Trash2 aria-hidden="true" />,
              danger: true,
              separatorBefore: (editable && !editing) || (note.status === 'failed' && Boolean(note.kind)),
              confirm: { text: '删除后无法恢复，确定删除？', confirmLabel: '删除' },
              onSelect: () => remove.mutate({ notebookId, noteId: note.id }, { onSuccess: onBack }),
            },
          ]}
          trigger={(props) => (
            <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label="更多操作" {...props}>
              <MoreVertical aria-hidden="true" />
            </button>
          )}
        />
      </header>
      {note.status === 'ready' ? (
        <div className="mo-note-toolbar">
          <Button type="button" size="sm" variant="outline" disabled={toSource.isPending || toSource.isSuccess} onClick={() => toSource.mutate({ notebookId, noteId: note.id })}>
            {toSource.isSuccess ? <Check aria-hidden="true" /> : <Repeat2 aria-hidden="true" />}{toSource.isSuccess ? '已转为来源' : '转为来源'}
          </Button>
          <Menu
            label="导出格式"
            align="start"
            items={[
              { key: 'md', label: 'Markdown（.md）', icon: <Download aria-hidden="true" />, onSelect: () => void exportAs('md') },
              { key: 'docx', label: 'Word（.docx）', icon: <Download aria-hidden="true" />, onSelect: () => void exportAs('docx') },
              {
                key: 'print',
                label: '打印 / 存为 PDF',
                icon: <Printer aria-hidden="true" />,
                onSelect: () => {
                  document.body.classList.add('mo-printing')
                  window.print()
                  document.body.classList.remove('mo-printing')
                },
              },
            ]}
            trigger={(props) => (
              <Button type="button" size="sm" variant="ghost" {...props} className={exportState === 'done' ? 'is-done' : undefined}>
                {exportState === 'busy' ? <span className="mo-ring" aria-hidden="true" /> : exportState === 'done' ? <Check aria-hidden="true" /> : <Download aria-hidden="true" />}
                {exportState === 'done' ? '已导出' : '导出'}
                <ChevronDown aria-hidden="true" />
              </Button>
            )}
          />
        </div>
      ) : null}
      {exportError ? <p role="alert" className="mo-studio-error px-4">{exportError}</p> : null}
      <div className="mo-nb-col-body mo-print-target">
        {note.status === 'generating' ? <StageStepper note={note} /> : null}
        {note.status === 'failed' ? (
          <div className="ui-callout ui-callout--danger mo-note-failed" role="alert">
            <p>{note.meta?.error ?? '生成失败，请重试。'}</p>
            {note.kind ? <Button type="button" size="sm" disabled={runBlocked} onClick={() => { if (!runBlocked) start.mutate({ notebookId, kind: note.kind!, focus: note.meta?.focus, intent: note.meta?.intent }) }}><Repeat2 aria-hidden="true" />按当前设置重新生成</Button> : null}
          </div>
        ) : null}
        {note.meta?.quality?.warning ? (
          <p className="mo-note-warning"><TriangleAlert className="size-3.5" aria-hidden="true" />{note.meta.quality.warning}</p>
        ) : null}
        {note.meta?.focus ? <p className="mo-note-focus"><Wand2 aria-hidden="true" />定制：{note.meta.focus}</p> : null}
        {note.status === 'ready' && note.kind === 'call_paths' ? (
          <div className="mo-print-hide">
            <CallPathView notebookId={notebookId} note={note} onAsk={onAsk} onOpenRef={onOpenRef} />
          </div>
        ) : null}
        {note.status === 'ready' && note.kind === 'quiz' && note.meta?.quiz?.length ? (
          <QuizView note={note} chunks={chunks} onOpenRef={onOpenRef} />
        ) : null}
        {note.status === 'ready' && note.kind === 'glossary' ? (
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
        {editing ? (
          <form
            className="grid gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              const content = draft.trim()
              if (!content) return
              update.mutate({ notebookId, noteId: note.id, content }, { onSuccess: () => setEditing(false) })
            }}
            onKeyDown={(event) => {
              if (event.key === 'Escape' && note.content?.trim()) {
                event.preventDefault()
                setEditing(false)
              } else if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
                event.preventDefault()
                event.currentTarget.requestSubmit()
              }
            }}
          >
            <Textarea
              aria-label="笔记内容"
              rows={14}
              autoFocus
              placeholder="在这里记录你的理解…（Ctrl/⌘+Enter 保存）"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
            />
            {update.isError ? <p role="alert" className="mo-studio-error">{notebookErrorText(update.error, '笔记没有保存。')}</p> : null}
            <div className="flex justify-end gap-2">
              {note.content?.trim() ? (
                <Button type="button" size="sm" variant="ghost" onClick={() => setEditing(false)}>取消</Button>
              ) : null}
              <Button type="submit" size="sm" disabled={update.isPending || !draft.trim()}>保存</Button>
            </div>
          </form>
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
