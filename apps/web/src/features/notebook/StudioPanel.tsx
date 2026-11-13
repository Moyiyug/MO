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
  useCreateNote,
  useDeleteNote,
  useNoteToSource,
  useUpdateNote,
} from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { QueryState } from '@/components/common/QueryState'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { BrandLoader, PhaseText, Skeleton } from '@/components/ui/loading'
import { Menu } from '@/components/ui/menu'
import { Textarea } from '@/components/ui/textarea'
import { isCompositionKey } from '@/lib/editorEnter'
import type { NotebookNote, StudioIntent, StudioKind } from '@/types/notebook'

import { CallPathView } from './callpath/CallPathView'
import { GlossaryView } from './GlossaryView'
import { NotebookMarkdown } from './NotebookMarkdown'
import { NotebookTitleEditor } from './NotebookTitleEditor'
import { notebookWriteUnconfirmed } from './notebookWrites'
import { relativeTime } from './notebookText'
import { QuizView } from './QuizView'
import { STAGE_LABEL, STAGE_ORDER, STUDIO_BY_KIND, STUDIO_KINDS, STUDIO_LABEL } from './studioKinds'
import type { ChunkIndex } from './useChunkIndex'
import type { StudioGeneration } from './useStudioGeneration'

const STUDIO_READABLE = { disclosure: 'document' } as const

export type ResearchAction = 'review' | 'scout' | 'create_task' | 'export'

export interface StudioPanelProps {
  notebookId: string
  notes: NotebookNote[]
  generation: StudioGeneration
  notesLoading?: boolean
  notesFailed?: boolean
  notesLoaded?: boolean
  onRetryNotes?: () => void
  onInspectSources?: () => void
  sourceSnapshot?: { ids: string[]; updatedAt: number }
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

type ContentDraft = { text: string; baseline: string; status: 'editing' | 'saving' | 'failed' }
type CustomDraft = { focus: string; intent: StudioIntent | '' }
type Customization = { active: StudioKind | null; drafts: Partial<Record<StudioKind, CustomDraft>> }
type Conversion = { state: 'pending' | 'failed' | 'unknown' } | { state: 'done'; sourceId: string; previousRead: number }
const EMPTY_CUSTOM_DRAFT: CustomDraft = { focus: '', intent: '' }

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
  return <StudioWorkspace key={props.notebookId} {...props} />
}

function StudioWorkspace(props: StudioPanelProps) {
  const { notebookId, notes, openNoteId, setOpenNoteId, generation } = props
  const [drafts, setDrafts] = useState<Record<string, ContentDraft>>({})
  const [customization, setCustomization] = useState<Customization>({ active: null, drafts: {} })
  const [conversions, setConversions] = useState<Record<string, Conversion>>({})
  // Only visited learning views stay mounted: their mutation observers own pending
  // and unconfirmed writes. This temporary state ends with the notebook workspace.
  const [visitedLearning, setVisitedLearning] = useState<string[]>([])
  const convert = useNoteToSource()
  const converting = useRef(false)
  const save = useUpdateNote()
  const saving = useRef(false)
  const setDraft = (id: string, next: ContentDraft | undefined) => {
    setDrafts((previous) => {
      if (next) return { ...previous, [id]: next }
      const remaining = { ...previous }
      delete remaining[id]
      return remaining
    })
  }
  const open = notes.find((note) => note.id === openNoteId) ?? null
  if (open && (open.kind === 'quiz' || open.kind === 'glossary') && !visitedLearning.includes(open.id)) {
    setVisitedLearning([...visitedLearning, open.id])
  }
  const viewers = notes.filter(note => note.id === open?.id || visitedLearning.includes(note.id))
  const renderViewer = (open: NotebookNote) => {
    const openKind = open.kind
    const recorded = conversions[open.id]
    const snapshot = props.sourceSnapshot
    const conversion = recorded?.state === 'done' && snapshot && snapshot.updatedAt > recorded.previousRead && !snapshot.ids.includes(recorded.sourceId)
      ? undefined
      : recorded?.state
    return <NoteViewer
      key={open.id}
      {...props}
      active={open.id === openNoteId}
      note={open}
      draft={drafts[open.id]}
      setDraft={(next) => setDraft(open.id, next)}
      savingAnother={save.isPending && save.variables?.noteId !== open.id}
      saveContent={(submitted) => {
        const content = submitted.text.trim()
        if (!content || saving.current) return
        saving.current = true
        setDraft(open.id, { ...submitted, status: 'saving' })
        save.mutate({ notebookId, noteId: open.id, content }, {
          onSuccess: (saved) => {
            setDrafts((previous) => {
              const current = previous[open.id]
              if (!current) return previous
              if (current.text !== submitted.text) return {
                ...previous, [open.id]: { ...current, baseline: saved?.content ?? content, status: 'editing' },
              }
              const remaining = { ...previous }
              delete remaining[open.id]
              return remaining
            })
            saving.current = false
          },
          onError: () => {
            setDrafts((previous) => {
              const current = previous[open.id]
              return current ? { ...previous, [open.id]: { ...current, status: 'failed' } } : previous
            })
            saving.current = false
          },
        })
      }}
      onBack={() => setOpenNoteId(null)}
      onRemoved={() => { setDraft(open.id, undefined); setOpenNoteId(null) }}
      conversion={conversion}
      conversionBusy={Object.values(conversions).some(({ state }) => state === 'pending')}
      onConvert={() => {
        if (converting.current || conversion === 'done' || conversion === 'unknown') return
        converting.current = true
        const record = (next: Conversion) => setConversions((previous) => ({ ...previous, [open.id]: next }))
        record({ state: 'pending' })
        convert.mutate({ notebookId, noteId: open.id }, {
          onSuccess: (source) => {
            converting.current = false
            record({ state: 'done', sourceId: source.id, previousRead: snapshot?.updatedAt ?? 0 })
          },
          onError: (error) => { converting.current = false; record({ state: notebookWriteUnconfirmed(error) ? 'unknown' : 'failed' }) },
        })
      }}
      onRegenerate={openKind && generation.canRun(openKind)
        ? () => generation.run(openKind, { focus: open.meta?.focus, intent: open.meta?.intent ?? undefined }) : undefined}
    />
  }
  return <>
    {!open ? <StudioHome {...props} drafts={drafts} customization={customization} setCustomization={setCustomization} /> : null}
    {viewers.map(renderViewer)}
  </>
}

function GenerationFeedback({ generation, onRetry }: { generation: StudioGeneration; onRetry?: () => void }) {
  return <>
    {generation.unconfirmedKinds.length ? <ActionFeedback state="unknown" description={`暂时无法确认${generation.unconfirmedKinds.map((kind) => STUDIO_LABEL[kind]).join('、')}是否已开始生成。`}
      action={onRetry ? <Button type="button" size="sm" variant="outline" onClick={onRetry}>核对产出</Button> : undefined} /> : null}
    {generation.failed ? <ActionFeedback state="submit-error" title="无法开始生成" description="请重试。" /> : null}
  </>
}

function StudioHome({
  notebookId, notes, notesLoading, notesFailed, notesLoaded, onRetryNotes, enabledSources, onResearch, onOpenSettings, onCollapse, setOpenNoteId, busy, drafts,
  generation, customization, setCustomization,
}: StudioPanelProps & {
  drafts: Record<string, ContentDraft>
  customization: Customization
  setCustomization: React.Dispatch<React.SetStateAction<Customization>>
}) {
  const createNote = useCreateNote()
  const remove = useDeleteNote()
  const update = useUpdateNote()
  const [renamingId, setRenamingId] = useState<string | null>(null)
  const openTimer = useRef<number | null>(null)
  useEffect(() => () => {
    if (openTimer.current !== null) window.clearTimeout(openTimer.current)
  }, [])
  const customizing = customization.active
  const customDraft = customizing ? customization.drafts[customizing] ?? EMPTY_CUSTOM_DRAFT : EMPTY_CUSTOM_DRAFT
  const updateCustomization = (kind: StudioKind, patch: Partial<CustomDraft>) => {
    setCustomization((previous) => ({
      ...previous,
      drafts: { ...previous.drafts, [kind]: { ...(previous.drafts[kind] ?? EMPTY_CUSTOM_DRAFT), ...patch } },
    }))
  }
  const clearCustomization = (kind: StudioKind, submitted?: CustomDraft) => {
    setCustomization((previous) => {
      if (submitted && submitted !== (previous.drafts[kind] ?? EMPTY_CUSTOM_DRAFT)) return previous
      const drafts = { ...previous.drafts }
      delete drafts[kind]
      return { active: previous.active === kind ? null : previous.active, drafts }
    })
  }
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
        <section className="m3-studio-group" aria-labelledby="studio-create-title">
          <h3 id="studio-create-title" className="m3-section-heading">创建学习材料</h3>
          <div className={`mo-studio-tiles ${noSources ? 'is-disabled' : ''}`}>
            {STUDIO_KINDS.map((item) => {
              const running = generation.generating.get(item.kind)
              const pending = generation.pendingKind === item.kind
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
                    disabled={!generation.canRun(item.kind)}
                    onClick={() => generation.run(item.kind)}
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
                    disabled={noSources}
                    onClick={() => {
                      setCustomization((previous) => ({ ...previous, active: previous.active === item.kind ? null : item.kind }))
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
                generation.run(customizing, {
                  focus: customDraft.focus,
                  intent: customDraft.intent || undefined,
                  onStarted: () => clearCustomization(customizing, customDraft),
                })
              }}
            >
              <p className="mo-studio-custom-title">
                <Wand2 aria-hidden="true" />定制「{STUDIO_LABEL[customizing]}」
              </p>
              <Textarea
                rows={2}
                autoFocus
                aria-label="学习材料重点"
                value={customDraft.focus}
                placeholder="这一份重点讲什么？例如：只讲训练时的标签分配；面向完全不懂检测的同学"
                onChange={(event) => updateCustomization(customizing, { focus: event.target.value })}
              />
              {customizing === 'study_guide' || customizing === 'principles' ? (
                <label className="flex items-center gap-2">
                  组织方式
                  <select
                    className="mo-quiz-input min-w-0"
                    value={customDraft.intent}
                    onChange={(event) => updateCustomization(customizing, { intent: event.target.value as StudioIntent | '' })}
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
                <Button type="button" size="sm" variant="ghost" onClick={() => clearCustomization(customizing)}>取消</Button>
                <Button type="submit" size="sm" disabled={!generation.canRun(customizing)}><Sparkles aria-hidden="true" />生成</Button>
              </div>
            </form>
          ) : null}
          <GenerationFeedback generation={generation} onRetry={onRetryNotes} />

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
        </section>

        <section className="m3-studio-group" aria-labelledby="studio-notes-title">
          <h3 id="studio-notes-title" className="m3-section-heading">已有产出与笔记</h3>
          {remove.isError ? <ActionFeedback state="submit-error" title="未能移除笔记" description="请重试。" /> : null}
          {createNote.isError ? <ActionFeedback state="submit-error" title="未能添加笔记" description="请重试。" /> : null}
          <QueryState isLoading={notesLoading} isError={notesFailed} hasData={notesLoaded} onRetry={onRetryNotes}
            isEmpty={!notesFailed && notes.length === 0 && !generation.pendingKind}
            emptyTitle="暂无产出或笔记" emptyDescription="生成学习材料，或在回答下选择「存为笔记」。"
            loadingSkeleton={<Skeleton shape="rows" />}>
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
                        <NotebookTitleEditor
                          title={note.title}
                          label="笔记标题"
                          saveLabel="保存标题"
                          failure="标题没有保存"
                          onClose={() => setRenamingId((current) => current === note.id ? null : current)}
                          onSave={(title, callbacks) => update.mutate({ notebookId, noteId: note.id, title }, callbacks)}
                        />
                      ) : (
                        <b
                          key={isGenerating ? 'title-gen' : 'title-done'}
                          data-note-title=""
                          className="line-clamp-2 [overflow-wrap:anywhere]"
                          title={note.title}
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
                      {drafts[note.id]?.status === 'saving' ? <small>正在保存…</small>
                        : drafts[note.id] && drafts[note.id].text !== drafts[note.id].baseline ? <small>未保存的修改</small> : null}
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
                        disabled={remove.isPending}
                        onClick={() => remove.mutate({ notebookId, noteId: note.id })}
                      >
                        <Square aria-hidden="true" />
                      </button>
                    ) : (
                      <Menu
                        label={`${note.title} 的操作`}
                        className="mo-studio-rowmenu"
                        items={[
                          { key: 'rename', label: '重命名', icon: <Pencil aria-hidden="true" />, disabled: update.isPending, onSelect: () => { cancelOpen(); setRenamingId(note.id) } },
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
                          <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label={`更多操作 ${note.title}`} {...props}>
                            <MoreVertical aria-hidden="true" />
                          </button>
                        )}
                      />
                    )}
                  </li>
                )
              })}
              {generation.pendingKind ? (
                <li className="is-generating is-pending" aria-hidden="true">
                  <div className="mo-studio-row"><Skeleton shape="row" className="flex-1" /></div>
                </li>
              ) : null}
            </ul>
          </QueryState>
        </section>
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
          <li key={stage} aria-current={index === current ? 'step' : undefined} className={index < current ? 'is-done' : index === current ? 'is-current' : ''}>
            <span aria-hidden="true">{index < current ? <Check /> : index + 1}</span>
            {STAGE_LABEL[stage]}
            <span className="sr-only">{index < current ? '，已完成' : index === current ? '，进行中' : '，未开始'}</span>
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
  onRemoved,
  onRegenerate,
  conversion,
  conversionBusy,
  onConvert,
  onInspectSources,
  generation,
  onRetryNotes,
  notesFailed,
  draft,
  setDraft,
  saveContent,
  savingAnother,
  active,
}: StudioPanelProps & {
  active: boolean
  note: NotebookNote
  onBack: () => void
  onRemoved: () => void
  onRegenerate?: () => void
  conversion?: Conversion['state']
  conversionBusy: boolean
  onConvert: () => void
  draft?: ContentDraft
  setDraft: (draft: ContentDraft | undefined) => void
  saveContent: (draft: ContentDraft) => void
  savingAnother: boolean
}) {
  const [renaming, setRenaming] = useState(false)
  // Hand-written and saved-from-chat notes are editable; Studio outputs are generated and stay read-only.
  const editable = note.origin !== 'studio' && note.status === 'ready'
  const [emptyEdit, setEmptyEdit] = useState(editable && !note.content?.trim())
  const [confirmDiscard, setConfirmDiscard] = useState(false)
  const composing = useRef(false)
  const cancelTrigger = useRef<HTMLButtonElement>(null)
  const content = note.content ?? ''
  const editing = editable && (Boolean(draft) || emptyEdit)
  const currentDraft: ContentDraft = draft ?? { text: content, baseline: content, status: 'editing' }
  const dirty = currentDraft.text !== currentDraft.baseline
  const saving = currentDraft.status === 'saving'
  const rename = useUpdateNote()
  const remove = useDeleteNote()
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
    } catch {
      setExportState('idle')
      setExportError('导出失败，请重试。')
    }
  }
  const discard = () => {
    setDraft(undefined)
    setEmptyEdit(false)
    setConfirmDiscard(false)
  }
  const cancel = () => {
    if (saving) return
    if (dirty) setConfirmDiscard(true)
    else discard()
  }
  return (
    <section aria-label={`笔记：${note.title}`} className={`mo-nb-col mo-nb-studio mo-nb-note-open tone-${kindInfo?.tone ?? 'note'}`}
      hidden={!active} inert={!active} style={!active ? { display: 'none' } : undefined}>
      {active ? <header className="mo-nb-col-head mo-note-head">
        <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label="返回 Studio" onClick={onBack}>
          <ArrowLeft aria-hidden="true" />
        </button>
        <div className="mo-note-crumb">
          <span><KindIcon aria-hidden="true" />Studio<ChevronRight aria-hidden="true" />{kindInfo?.label ?? (note.origin === 'message' ? '来自对话' : '笔记')}</span>
          {renaming ? (
            <NotebookTitleEditor
              title={note.title}
              label="笔记标题"
              saveLabel="保存标题"
              failure="标题没有保存"
              onClose={() => setRenaming(false)}
              onSave={(title, callbacks) => rename.mutate({ notebookId, noteId: note.id, title }, callbacks)}
            />
          ) : (
            <h2
              className="line-clamp-2 [overflow-wrap:anywhere]"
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
            ...(editable && !editing ? [{ key: 'edit', label: '编辑内容', icon: <Pencil aria-hidden="true" />, onSelect: () => setDraft({ text: content, baseline: content, status: 'editing' }) }] : []),
            ...(note.status !== 'generating' ? [{ key: 'rename', label: '重命名', icon: <Pencil aria-hidden="true" />, disabled: renaming, onSelect: () => setRenaming(true) }] : []),
            {
              key: 'delete',
              label: note.status === 'generating' ? '停止生成' : '删除',
              icon: <Trash2 aria-hidden="true" />,
              danger: true,
              separatorBefore: (editable && !editing) || (note.status === 'failed' && Boolean(note.kind)),
              disabled: saving || remove.isPending,
              confirm: note.status === 'generating'
                ? { text: '停止生成并移除这项产出？', confirmLabel: '停止生成' }
                : { text: dirty ? '删除笔记并丢弃未保存的修改？' : '删除后无法恢复，确定删除？', confirmLabel: '删除' },
              onSelect: () => remove.mutate({ notebookId, noteId: note.id }, { onSuccess: onRemoved }),
            },
          ]}
          trigger={(props) => (
            <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label="更多操作" {...props}>
              <MoreVertical aria-hidden="true" />
            </button>
          )}
        />
      </header> : null}
      {active && note.status === 'ready' ? (
        <div className="mo-note-toolbar">
          <Button type="button" size="sm" variant="outline" disabled={dirty || saving || conversionBusy || conversion === 'done' || conversion === 'unknown'} onClick={onConvert}>
            {conversion === 'done' ? <Check aria-hidden="true" /> : <Repeat2 aria-hidden="true" />}
            {conversion === 'done' ? '已转为来源' : conversion === 'pending' ? '正在转为来源…' : '转为来源'}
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
              <Button type="button" size="sm" variant="ghost" {...props} disabled={dirty || saving || exportState === 'busy'} className={exportState === 'done' ? 'is-done' : undefined}>
                {exportState === 'busy' ? <span className="mo-ring" aria-hidden="true" /> : exportState === 'done' ? <Check aria-hidden="true" /> : <Download aria-hidden="true" />}
                {exportState === 'done' ? '已导出' : '导出'}
                <ChevronDown aria-hidden="true" />
              </Button>
            )}
          />
        </div>
      ) : null}
      <div className="mo-nb-col-body mo-print-target">
        {note.status === 'failed' && note.kind && notesFailed ? <ActionFeedback state="stale" description="核对已有产出后才能重新生成。"
          action={onRetryNotes ? <Button type="button" variant="outline" size="sm" onClick={onRetryNotes}>重试读取</Button> : undefined} /> : null}
        {exportError ? <ActionFeedback state="submit-error" title={exportError} /> : null}
        {remove.isError ? <ActionFeedback state="submit-error" title="未能移除笔记" description="请重试。" /> : null}
        {conversion === 'failed' ? <ActionFeedback state="submit-error" title="未能转为来源" description="请重试。" /> : null}
        {conversion === 'unknown' ? <ActionFeedback state="unknown" description="暂时无法确认这条笔记是否已转为来源。请在来源列表查看。"
          action={onInspectSources ? <Button type="button" size="sm" variant="outline" onClick={onInspectSources}>核对来源</Button> : undefined} /> : null}
        {note.status === 'generating' ? <StageStepper note={note} /> : null}
        {note.status === 'failed' ? (
          <ActionFeedback state="submit-error" title="生成失败"
            action={note.kind ? <Button type="button" size="sm" disabled={!onRegenerate} onClick={onRegenerate}><Repeat2 aria-hidden="true" />{generation.pendingKind === note.kind ? '正在提交…' : '按当前设置重新生成'}</Button> : undefined} />
        ) : null}
        <GenerationFeedback generation={generation} onRetry={onRetryNotes} />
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
          <QuizView note={note} chunks={chunks} onOpenRef={onOpenRef} active={active} />
        ) : null}
        {note.status === 'ready' && note.kind === 'glossary' ? (
          <>
            <div className="mo-print-hide">
              <GlossaryView note={note} chunks={chunks} onOpenRef={onOpenRef} onEvidence={onEvidence} active={active} />
            </div>
            {/* Printing a deck makes no sense: print/PDF gets the full table instead. */}
            <div className="mo-print-only">
              <NotebookMarkdown content={note.content} evidenceIds={note.evidence_ids} chunks={chunks} className="mo-note-body" />
            </div>
          </>
        ) : null}
        {editing ? (
          <form
            className="m3-note-editor"
            onSubmit={(event) => {
              event.preventDefault()
              if (saving || savingAnother || composing.current || !dirty || !currentDraft.text.trim()) return
              setEmptyEdit(false)
              saveContent(currentDraft)
            }}
            onKeyDown={(event) => {
              if (isCompositionKey(event, composing.current)) return
              if (event.key === 'Escape') {
                event.preventDefault()
                cancel()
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
              placeholder="在这里记录你的理解…"
              value={currentDraft.text}
              onCompositionStart={() => { composing.current = true }}
              onCompositionEnd={() => { composing.current = false }}
              onChange={(event) => setDraft({ ...currentDraft, text: event.target.value })}
            />
            {currentDraft.status === 'failed' ? <ActionFeedback state="submit-error" title="笔记没有保存" description="草稿已保留，请重试。" /> : null}
            <div className="m3-note-editor-actions">
              <p role="status" className="m3-control-text text-m3-on-surface-variant">
                {saving ? '正在保存…' : dirty ? '未保存的修改' : '暂无修改'}
              </p>
              <Button ref={cancelTrigger} type="button" size="sm" variant="ghost" disabled={saving} onClick={cancel}>取消</Button>
              <Button type="submit" size="sm" disabled={saving || savingAnother || !dirty || !currentDraft.text.trim()}>保存</Button>
            </div>
          </form>
        ) : null}
        {editable && !editing && content.trim() ? <p className="m3-control-text text-m3-on-surface-variant">已保存</p> : null}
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
      <Dialog open={active && confirmDiscard} onOpenChange={setConfirmDiscard}>
        <DialogContent returnFocusRef={cancelTrigger}>
          <DialogHeader>
            <DialogTitle>丢弃未保存的修改？</DialogTitle>
            <DialogDescription>丢弃后会恢复到上次保存的笔记内容。</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setConfirmDiscard(false)}>继续编辑</Button>
            <Button type="button" variant="destructive" onClick={discard}>丢弃修改</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
