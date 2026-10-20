import { ArrowDown, ChevronLeft, FolderGit2, GraduationCap, Lightbulb, MessagesSquare, PanelLeftOpen, PanelRightOpen, Plus, RefreshCw, Settings2 } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { useSubmitConversationMessage } from '@/api/conversations'
import {
  useAddSource,
  useCreateNote,
  useNotebookGuide,
  useNotebookNotes,
  useNotebookSettings,
  useNotebookSources,
  useRenameNotebook,
  useStartStudio,
  useUpdateNotebookSettings,
  useTaskOptions,
} from '@/api/notebooks'
import { routePaths } from '@/app/routePaths'
import { Button } from '@/components/ui/button'
import { AgentContextDrawer } from '@/features/agent/components/AgentContextDrawer'
import type { AgentComposerProps } from '@/features/agent/components/AgentComposer'
import type { MessageTimelineProps } from '@/features/agent/components/MessageTimeline'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import { useAgentUiStore } from '@/stores/agentUiStore'
import type { AgentToolChoice, Conversation, ConversationMessage } from '@/types/agent'
import type { NotebookSource } from '@/types/notebook'

import { AddSourceDialog } from './AddSourceDialog'
import { glossaryReviewRequest } from './glossary'
import { GuidedLearningView } from './GuidedLearningView'
import { CreateTaskDialog, ExportDialog } from './ResearchDialogs'
import { NotebookMarkdown } from './NotebookMarkdown'
import { NotebookSettingsDialog } from './NotebookSettingsDialog'
import { maskTaskIds, notebookTitle } from './notebookText'
import { SourcesPanel } from './SourcesPanel'
import { StudioPanel, type ResearchAction } from './StudioPanel'
import { useChunkIndex } from './useChunkIndex'

const ANSWER_READABLE = { disclosure: 'answer' } as const

type SkillId = 'report-critic' | 'literature-scout' | 'task-workflow'

export interface NotebookLayoutProps {
  conversationId: string
  conversation: Conversation
  messages: ConversationMessage[]
  streamConnection: string
  archived: boolean
  activeTurn: boolean
  evidenceTaskIds: Record<string, string>
  onEvidence: (evidenceId: string) => void
  composer: (extra: Partial<AgentComposerProps>) => ReactNode
  timeline: (extra: Partial<MessageTimelineProps>) => ReactNode
}

export function NotebookLayout({
  conversationId,
  conversation,
  messages,
  streamConnection,
  archived,
  activeTurn,
  evidenceTaskIds,
  onEvidence,
  composer,
  timeline,
}: NotebookLayoutProps) {
  const sources = useNotebookSources(conversationId)
  const notes = useNotebookNotes(conversationId)
  const guide = useNotebookGuide(conversationId)
  const taskOptions = useTaskOptions('')
  const chunks = useChunkIndex(conversationId, sources.data)
  const submit = useSubmitConversationMessage()
  const addSource = useAddSource()
  const createNote = useCreateNote()
  const settings = useNotebookSettings(conversationId)
  const updateSettings = useUpdateNotebookSettings()
  const startStudio = useStartStudio()
  const guidedOn = Boolean(settings.data?.guided)
  const setGuided = (on: boolean) => {
    if (!settings.data || on === guidedOn) return
    updateSettings.mutate({ notebookId: conversationId, settings: { ...settings.data, guided: on } })
  }
  const openSourcePreview = useAgentUiStore((state) => state.openSourcePreview)
  const openAddSource = useAgentUiStore((state) => state.openAddSource)
  const [leftOpen, setLeftOpen] = useState(true)
  const [rightOpen, setRightOpen] = useState(true)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const [createTaskOpen, setCreateTaskOpen] = useState(false)
  const [openNoteId, setOpenNoteId] = useState<string | null>(null)
  const [sendError, setSendError] = useState<string | null>(null)

  const titleById = useMemo(
    () => Object.fromEntries((taskOptions.data ?? []).map((task) => [task.task_id, task.title])),
    [taskOptions.data],
  )
  const sourceList = useMemo(() => sources.data ?? [], [sources.data])
  const enabled = sourceList.filter((source) => source.enabled)
  const savedMessageIds = useMemo(
    () => new Set((notes.data ?? []).flatMap((note) => (note.source_message_id ? [note.source_message_id] : []))),
    [notes.data],
  )

  const send = useCallback(
    async (content: string, options: { skill?: SkillId; taskId?: string | null } = {}) => {
      if (activeTurn || archived) {
        setSendError('Agent 正在回复，请稍候再试。')
        return
      }
      setSendError(null)
      try {
        await submit.mutateAsync({
          conversationId,
          payload: {
            content,
            idempotency_key: createIdempotencyKey('message'),
            preferred_skill_id: options.skill ?? null,
            bound_task_id: options.taskId ?? null,
          },
        })
      } catch {
        setSendError('消息未发送，请检查连接后重试。')
      }
    },
    [activeTurn, archived, conversationId, submit],
  )

  const openRef = useCallback(
    (ref: string) => {
      const chunk = chunks.byRef[ref]
      const sourceId = chunk?.sourceId ?? chunks.sourceIdByPrefix[ref.split('.')[0]]
      if (!sourceId) return
      setLeftOpen(true)
      openSourcePreview({ notebookId: conversationId, sourceId, highlightRef: chunk ? ref : null })
    },
    [chunks, conversationId, openSourcePreview],
  )

  const taskSources = enabled.filter((source) => source.task_id)
  const startResearch = (action: ResearchAction, source?: NotebookSource) => {
    if (action === 'export') return setExportOpen(true)
    if (action === 'create_task') return setCreateTaskOpen(true)
    const target = source ?? taskSources.find((item) => item.kind === 'task') ?? taskSources[0]
    if (!target) {
      openAddSource(conversationId, 'task', action === 'review' ? 'review' : 'scout')
      return
    }
    const name = target.kind === 'repo' ? (titleById[target.task_id!] ?? target.title) : target.title
    if (action === 'review') {
      void send(`审阅「${name}」的研究报告：指出最影响可信度的一处问题，并直接提出改写。`, { skill: 'report-critic', taskId: target.task_id })
    } else {
      void send(`给「${name}」的报告补充论文证据，补完后更新受影响的章节。`, { skill: 'literature-scout', taskId: target.task_id })
    }
  }

  const onChooseTask = (choice: AgentToolChoice) => {
    addSource.mutate(
      { notebookId: conversationId, payload: { kind: 'task', task_id: choice.task_id } },
      { onSuccess: () => void send(`就用「${choice.title}」这个任务，继续刚才的请求。`, { taskId: choice.task_id }) },
    )
  }

  const onSaveNote = (message: ConversationMessage) =>
    createNote.mutate({ notebookId: conversationId, payload: { source_message_id: message.id } })

  // auto-scroll: stick to bottom while the user is near it
  const scroller = useRef<HTMLDivElement>(null)
  const [atBottom, setAtBottom] = useState(true)
  const lastSeq = messages[messages.length - 1]?.seq ?? 0
  useEffect(() => {
    const node = scroller.current
    if (node && atBottom) node.scrollTop = node.scrollHeight
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lastSeq, activeTurn])
  useEffect(() => {
    const node = scroller.current
    if (node) node.scrollTop = node.scrollHeight
  }, [conversationId])
  // Cards that appear without a new message (approval, tool rows, choice card) still pin the view.
  const atBottomRef = useRef(true)
  useEffect(() => {
    atBottomRef.current = atBottom
  }, [atBottom])
  useEffect(() => {
    const node = scroller.current
    const content = node?.firstElementChild
    if (!node || !content || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => {
      if (atBottomRef.current) node.scrollTop = node.scrollHeight
    })
    observer.observe(content)
    return () => observer.disconnect()
  }, [conversationId])

  const title = notebookTitle(conversation.title, titleById)
  const hasMessages = messages.length > 0
  const questions = guide.data?.questions ?? []

  const emptyState = (
    <NotebookGuidePanel
      hasSources={sourceList.length > 0}
      loading={sources.isLoading || guide.isLoading}
      guide={guide.data}
      onAddRepo={() => openAddSource(conversationId, 'repo')}
      onOpenSettings={() => setSettingsOpen(true)}
      onAsk={(question) => void send(question)}
      onOpenRef={openRef}
      disabled={activeTurn || archived}
    />
  )

  return (
    <div className="mo-nb-page">
      <NotebookHeader
        notebookId={conversationId}
        title={title}
        rawTitle={conversation.title ?? ''}
        streamConnection={streamConnection}
        archived={archived}
        onOpenSettings={() => setSettingsOpen(true)}
        guided={guidedOn}
        onGuided={settings.data && !archived ? setGuided : undefined}
      />
      <div className={`mo-nb-grid ${leftOpen ? '' : 'no-left'} ${rightOpen ? '' : 'no-right'}`}>
        {leftOpen ? (
          <SourcesPanel
            notebookId={conversationId}
            sources={sourceList}
            loading={sources.isLoading}
            chunks={chunks}
            onAsk={(question) => void send(question)}
            onCollapse={() => setLeftOpen(false)}
          />
        ) : (
          <button type="button" className="mo-nb-rail" aria-label="展开来源栏" onClick={() => setLeftOpen(true)}>
            <PanelLeftOpen className="size-4" aria-hidden="true" />
            <span>来源 {sourceList.length}</span>
          </button>
        )}

        {guidedOn ? (
          <GuidedLearningView
            notebookId={conversationId}
            chunks={chunks}
            enabledSources={enabled.length}
            onOpenRef={openRef}
            onExit={() => setGuided(false)}
            onReviewCards={() => {
              const glossary = (notes.data ?? []).find((note) => note.kind === 'glossary' && note.status !== 'failed')
              setRightOpen(true)
              if (glossary) {
                glossaryReviewRequest.noteId = glossary.id
                setOpenNoteId(glossary.id)
              }
              else startStudio.mutate({ notebookId: conversationId, kind: 'glossary' }, { onSuccess: (note) => setOpenNoteId(note.id) })
            }}
            onWeakQuiz={() => {
              setRightOpen(true)
              startStudio.mutate(
                { notebookId: conversationId, kind: 'quiz', focus: '重点考我在引导学习里答错或跳过的概念' },
                { onSuccess: (note) => setOpenNoteId(note.id) },
              )
            }}
          />
        ) : (
        <section className="mo-nb-chat" aria-label="对话">
          <header className="mo-nb-col-head mo-nb-chat-head">
            <h2>对话</h2>
            <span className="mo-nb-chat-scope">基于 {enabled.length} 个已勾选来源</span>
            {settings.data && !archived ? (
              <button type="button" className="mo-guided-chip ml-auto" onClick={() => setGuided(true)} title="切换到引导学习：按路线一步步讲解 + 检查题">
                <GraduationCap className="size-3.5" aria-hidden="true" />引导学习
              </button>
            ) : null}
          </header>
          <div ref={scroller} className="mo-nb-chat-scroll" onScroll={(event) => {
            const node = event.currentTarget
            setAtBottom(node.scrollHeight - node.scrollTop - node.clientHeight < 120)
          }}>
            <div className="mo-nb-thread">
            {timeline({
              emptyState,
              renderAssistantMarkdown: (message) => (
                <NotebookMarkdown
                  content={message.content}
                  evidenceIds={message.evidence_ids}
                  chunks={chunks}
                  onSourceRef={openRef}
                  onEvidence={onEvidence}
                  className="mo-msg-prose"
                  readable={ANSWER_READABLE}
                />
              ),
              onSaveNote,
              savedMessageIds,
              onChooseTask,
              formatUserText: (text) => maskTaskIds(text, titleById),
            })}
            <div className="h-6" />
            </div>
          </div>
          {!atBottom ? (
            <button type="button" className="mo-nb-jump" onClick={() => { const node = scroller.current; if (node) node.scrollTop = node.scrollHeight }}>
              <ArrowDown className="size-3.5" aria-hidden="true" />回到最新
            </button>
          ) : null}
          <div className="mo-nb-compose">
            {hasMessages && questions.length > 0 && !activeTurn ? (
              <div className="mo-nb-suggest" aria-label="建议问题">
                {questions.slice(0, 4).map((question) => (
                  <button key={question} type="button" onClick={() => void send(question)}>{question.replaceAll('`', '')}</button>
                ))}
              </div>
            ) : null}
            {sendError ? <p role="alert" className="px-2 pb-1 text-xs text-[var(--mo-danger)]">{sendError}</p> : null}
            {composer({
              leading: (
                <button
                  type="button"
                  className="mo-composer-plus"
                  aria-label="添加来源"
                  title="添加来源（仓库 / 任务 / 网页 / 文本 / 文件）"
                  onClick={() => openAddSource(conversationId, 'menu')}
                >
                  <Plus className="size-4" aria-hidden="true" />
                </button>
              ),
              footerHint: `${enabled.length} 个来源`,
              variant: 'card',
            })}
          </div>
        </section>
        )}

        {rightOpen ? (
          <StudioPanel
            notebookId={conversationId}
            notes={notes.data ?? []}
            enabledSources={enabled.length}
            chunks={chunks}
            busy={activeTurn || archived}
            onAsk={(question) => void send(question)}
            onOpenRef={openRef}
            onEvidence={onEvidence}
            onResearch={(action) => startResearch(action)}
            onOpenSettings={() => setSettingsOpen(true)}
            onCollapse={() => setRightOpen(false)}
            openNoteId={openNoteId}
            setOpenNoteId={setOpenNoteId}
          />
        ) : (
          <button type="button" className="mo-nb-rail is-right" aria-label="展开 Studio" onClick={() => setRightOpen(true)}>
            <PanelRightOpen className="size-4" aria-hidden="true" />
            <span>Studio</span>
          </button>
        )}
      </div>
      <AddSourceDialog
        notebookId={conversationId}
        onAdded={(source, intent) => {
          if (intent === 'review' || intent === 'scout') startResearch(intent, source)
        }}
      />
      <NotebookSettingsDialog notebookId={conversationId} open={settingsOpen} onOpenChange={setSettingsOpen} />
      <ExportDialog notebookId={conversationId} open={exportOpen} onOpenChange={setExportOpen} sources={sourceList} titleById={titleById} />
      <CreateTaskDialog
        open={createTaskOpen}
        onOpenChange={setCreateTaskOpen}
        sources={enabled}
        onSubmit={(goal) => {
          setCreateTaskOpen(false)
          void send(`新建研究任务：${goal}`, { skill: 'task-workflow' })
        }}
      />
      <AgentContextDrawer evidenceTaskIds={evidenceTaskIds} />
    </div>
  )
}

function NotebookHeader({
  notebookId,
  title,
  rawTitle,
  streamConnection,
  archived,
  onOpenSettings,
  guided,
  onGuided,
}: {
  notebookId: string
  title: string
  rawTitle: string
  streamConnection: string
  archived: boolean
  onOpenSettings: () => void
  guided: boolean
  onGuided?: (on: boolean) => void
}) {
  const rename = useRenameNotebook()
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState(rawTitle)
  return (
    <header className="mo-nb-head">
      <Link to={routePaths.agent.list()} className="mo-nb-back" aria-label="返回笔记本列表">
        <ChevronLeft className="size-4" aria-hidden="true" />笔记本
      </Link>
      {editing ? (
        <form
          className="min-w-0 flex-1"
          onSubmit={(event) => {
            event.preventDefault()
            const next = value.trim()
            if (next) rename.mutate({ notebookId, title: next }, { onSuccess: () => setEditing(false) })
          }}
        >
          <input
            autoFocus
            className="mo-nb-title-input"
            aria-label="笔记本名称"
            value={value}
            maxLength={200}
            onChange={(event) => setValue(event.target.value)}
            onBlur={() => setEditing(false)}
            onKeyDown={(event) => {
              if (event.key === 'Escape') setEditing(false)
            }}
          />
        </form>
      ) : (
        <h1 className="mo-nb-title" title="点击重命名">
          <button type="button" disabled={archived} onClick={() => { setValue(rawTitle || title); setEditing(true) }}>{title}</button>
        </h1>
      )}
      <div className="ml-auto flex items-center gap-2 text-xs text-[var(--mo-ink-muted)]">
        {streamConnection === 'reconnecting' ? <span role="status" className="inline-flex items-center gap-1"><RefreshCw className="size-3.5 animate-spin" aria-hidden="true" />正在重新连接…</span> : null}
        {archived ? <span className="mo-chip-muted">此笔记本已归档（只读）</span> : null}
        {onGuided ? (
          <div className="mo-guided-toggle" role="radiogroup" aria-label="学习方式">
            <button type="button" role="radio" aria-checked={!guided} onClick={() => onGuided(false)}>
              <MessagesSquare className="size-3.5" aria-hidden="true" />对话
            </button>
            <button type="button" role="radio" aria-checked={guided} onClick={() => onGuided(true)}>
              <GraduationCap className="size-3.5" aria-hidden="true" />引导学习
            </button>
          </div>
        ) : null}
        <Button type="button" size="sm" variant="outline" onClick={onOpenSettings}>
          <Settings2 aria-hidden="true" />学习目标
        </Button>
      </div>
    </header>
  )
}

function NotebookGuidePanel({
  hasSources,
  loading,
  guide,
  onAddRepo,
  onOpenSettings,
  onAsk,
  onOpenRef,
  disabled,
}: {
  hasSources: boolean
  loading: boolean
  guide: ReturnType<typeof useNotebookGuide>['data']
  onAddRepo: () => void
  onOpenSettings: () => void
  onAsk: (question: string) => void
  onOpenRef: (ref: string) => void
  disabled: boolean
}) {
  if (loading) return <p className="mo-thread-wrap py-16 text-center text-sm text-[var(--mo-ink-muted)]" role="status">正在准备笔记本…</p>
  if (!hasSources) {
    return (
      <div className="mo-nb-hero">
        <FolderGit2 className="size-9 text-[var(--mo-cobalt)]" aria-hidden="true" />
        <h2>添加一个仓库开始学习</h2>
        <p>把 GitHub 仓库或 MO 已分析过的仓库加为来源，MO 会给出阅读路线、核心原理、调用路径，回答都能点回具体文件和代码行。</p>
        <p className="mo-nb-hero-q">这个笔记本想帮你做什么？</p>
        <div className="mo-nb-hero-actions">
          <button type="button" onClick={onAddRepo}><FolderGit2 className="size-4" aria-hidden="true" />从一个仓库开始学习</button>
          <button type="button" onClick={onOpenSettings}><Lightbulb className="size-4" aria-hidden="true" />我想搞懂某个功能</button>
        </div>
      </div>
    )
  }
  if (!guide) return null
  return (
    <div className="mo-nb-guide">
      <p className="mo-nb-guide-kicker">{guide.enabled_count}/{guide.source_count} 个来源已勾选</p>
      <h2>{guide.title}</h2>
      {guide.summary ? <p className="mo-nb-guide-summary">{guide.summary}</p> : null}
      {guide.read_first.length ? (
        <div className="mo-nb-readfirst">
          <p className="mo-nb-section-label">建议先读</p>
          <ol>
            {guide.read_first.map((item) => (
              <li key={item.path}>
                <button type="button" disabled={!item.ref} onClick={() => item.ref && onOpenRef(item.ref)}>
                  <code>{item.path}</code>
                  <span>{item.reason}</span>
                </button>
              </li>
            ))}
          </ol>
        </div>
      ) : null}
      {guide.questions.length ? (
        <div className="mo-nb-questions">
          <p className="mo-nb-section-label">可以这样问</p>
          {guide.questions.map((question) => (
            <button key={question} type="button" disabled={disabled} onClick={() => onAsk(question)}>{question.replaceAll('`', '')}</button>
          ))}
        </div>
      ) : null}
    </div>
  )
}
