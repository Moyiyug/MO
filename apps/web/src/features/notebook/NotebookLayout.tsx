import { ArrowDown, ArrowLeft, ChevronDown, CornerDownRight, FolderGit2, GraduationCap, Layers, Lightbulb, MessagesSquare, MoreVertical, Plus, RefreshCw, Settings2 } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { useSubmitConversationMessage } from '@/api/conversations'
import {
  useAddSource,
  useCreateNote,
  useNotebookGuide,
  useNotebookNotes,
  useNotebookRunBlocked,
  useNotebookSettings,
  useNotebookSources,
  usePatchNotebookSettings,
  useRenameNotebook,
  useStartStudio,
  useTaskOptions,
} from '@/api/notebooks'
import { HeaderPortal } from '@/app/layouts/headerSlot'
import { routePaths } from '@/app/routePaths'
import { Menu } from '@/components/ui/menu'
import { LoaderBlock } from '@/components/ui/loading'
import { Segmented } from '@/components/ui/segmented'
import { AgentContextDrawer } from '@/features/agent/components/AgentContextDrawer'
import type { AgentComposerProps } from '@/features/agent/components/AgentComposer'
import type { MessageTimelineProps } from '@/features/agent/components/MessageTimeline'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import { useAgentUiStore } from '@/stores/agentUiStore'
import type { AgentToolChoice, Conversation, ConversationMessage } from '@/types/agent'
import type { NotebookSource } from '@/types/notebook'

import { AddSourceDialog } from './AddSourceDialog'
import { DiscoverSourcesDialog } from './DiscoverSourcesDialog'
import { glossaryReviewRequest } from './glossary'
import { GuidedLearningView } from './GuidedLearningView'
import { LensQuickSwitch } from './LensQuickSwitch'
import { lensOption } from './lens'
import { RUN_BLOCKED_TEXT } from './settingsWrite'
import { CreateTaskDialog, ExportDialog } from './ResearchDialogs'
import { NotebookMarkdown } from './NotebookMarkdown'
import { NotebookSettingsDialog } from './NotebookSettingsDialog'
import { SourcesRail, StudioRail } from './NotebookRails'
import { maskTaskIds, notebookTitle } from './notebookText'
import { SourcesPanel } from './SourcesPanel'
import { StudioPanel, type ResearchAction } from './StudioPanel'
import { useChunkIndex } from './useChunkIndex'
import { useProposal } from '@/api/proposals'
import { ProposalPanel } from '@/features/proposal/ProposalPanel'
import { ProposalStageRail } from '@/features/proposal/ProposalStageRail'
import { ProposalEmptyState } from '@/features/proposal/ProposalEmptyState'
import { useProposalAction } from '@/api/proposals'
import type { ProposalStage } from '@/types/proposal'

/** Typography only — no disclosure fold on chat bubbles (playtest: users hated mid-answer「展开详情»). */
const ANSWER_READABLE = true

type SkillId = 'report-critic' | 'literature-scout' | 'task-workflow' | 'notebook-qa'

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
  /** Manual compaction from the chat menu (same as typing /compact). */
  onCompact?: () => void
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
  onCompact,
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
  const patchSettings = usePatchNotebookSettings(conversationId)
  const runBlocked = useNotebookRunBlocked(conversationId)
  const startStudio = useStartStudio()
  const guidedOn = Boolean(settings.data?.guided)
  const setGuided = (on: boolean) => {
    if (!settings.data || on === guidedOn || runBlocked) return
    patchSettings.mutate({ guided: on, expected_revision: settings.data.revision })
  }
  const openSourcePreview = useAgentUiStore((state) => state.openSourcePreview)
  const openAddSource = useAgentUiStore((state) => state.openAddSource)
  const openDiscover = useAgentUiStore((state) => state.openDiscover)
  const [leftOpen, setLeftOpen] = useState(true)
  const [rightOpen, setRightOpen] = useState(true)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)
  const [createTaskOpen, setCreateTaskOpen] = useState(false)
  const [openNoteId, setOpenNoteId] = useState<string | null>(null)
  const [sendError, setSendError] = useState<string | null>(null)
  const isProposal = conversation.kind === 'proposal'
  const proposal = useProposal(conversationId, isProposal, isProposal && activeTurn)
  const proposalAction = useProposalAction(conversationId)
  const [viewingStage, setViewingStage] = useState<ProposalStage | null>(null)
  const proposalStage = proposal.data?.stage
  const [seenStage, setSeenStage] = useState(proposalStage)
  if (seenStage !== proposalStage) {
    setSeenStage(proposalStage)
    setViewingStage(null)
  }
  const proposalSeq = messages[messages.length - 1]?.seq ?? 0
  const refetchProposal = proposal.refetch
  useEffect(() => {
    if (isProposal) void refetchProposal()
  }, [isProposal, proposalSeq, activeTurn, refetchProposal])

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
      if (runBlocked) {
        setSendError(RUN_BLOCKED_TEXT)
        return
      }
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
    [activeTurn, archived, conversationId, runBlocked, submit],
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

  const modeSwitch = settings.data && !archived ? (
    <Segmented
      ariaLabel="学习方式"
      size="sm"
      value={guidedOn ? 'guided' : 'chat'}
      disabled={runBlocked}
      onChange={(value) => setGuided(value === 'guided')}
      options={[
        { value: 'chat', label: '对话', icon: <MessagesSquare aria-hidden="true" /> },
        { value: 'guided', label: '引导学习', icon: <GraduationCap aria-hidden="true" />, title: '按路线一步步讲解 + 检查题' },
      ]}
    />
  ) : null

  const emptyState = isProposal ? (
    <ProposalEmptyState seed={proposal.data?.seed ?? ''} disabled={activeTurn || archived || runBlocked} onSend={(text) => void send(text)} />
  ) : (
    <NotebookGuidePanel
      hasSources={sourceList.length > 0}
      loading={sources.isLoading || guide.isLoading}
      guide={guide.data}
      onAddRepo={() => openAddSource(conversationId, 'repo')}
      onOpenSettings={() => setSettingsOpen(true)}
      onAsk={(question) => void send(question)}
      onOpenRef={openRef}
      disabled={activeTurn || archived || runBlocked}
    />
  )

  return (
    <div className="mo-nb-page">
      <HeaderPortal fallbackClassName="mo-nb-head-fallback">
        <NotebookHeader
          notebookId={conversationId}
          title={title}
          rawTitle={conversation.title ?? ''}
          streamConnection={streamConnection}
          archived={archived}
          isProposal={isProposal}
        />
      </HeaderPortal>
      <div className={`mo-nb-grid ${isProposal ? 'mo-nb-grid--proposal' : `${leftOpen ? '' : 'no-left'} ${rightOpen ? '' : 'no-right'}`}`}>
        {isProposal ? (
          proposal.data ? (
            <ProposalStageRail view={proposal.data} viewing={viewingStage ?? proposal.data.stage} onView={setViewingStage}
              busy={proposalAction.isPending} onUpgrade={() => proposalAction.mutate({ type: 'depth', depth: 'deep' })} />
          ) : <aside className="mo-nb-col"><LoaderBlock phase="正在读取开题进度" /></aside>
        ) : leftOpen ? (
          <SourcesPanel
            notebookId={conversationId}
            sources={sourceList}
            loading={sources.isLoading}
            chunks={chunks}
            onAsk={(question) => void send(question)}
            onCollapse={() => setLeftOpen(false)}
          />
        ) : (
          <SourcesRail
            sources={sourceList}
            onExpand={() => setLeftOpen(true)}
            onAdd={() => openAddSource(conversationId, 'menu')}
            onOpenSource={(source) => {
              setLeftOpen(true)
              openSourcePreview({ notebookId: conversationId, sourceId: source.id })
            }}
          />
        )}

        {guidedOn ? (
          <GuidedLearningView
            notebookId={conversationId}
            chunks={chunks}
            enabledSources={enabled.length}
            onOpenRef={openRef}
            onExit={() => setGuided(false)}
            initialGoal={
              isProposal && proposal.data?.guided_offer?.status === 'accepted'
                ? proposal.data.guided_offer.topic
                : undefined
            }
            modeSwitch={modeSwitch}
            lensSwitch={<LensQuickSwitch notebookId={conversationId} archived={archived} />}
            onOpenSettings={() => setSettingsOpen(true)}
            onReviewCards={() => {
              if (runBlocked) return
              const glossary = (notes.data ?? []).find((note) => note.kind === 'glossary' && note.status !== 'failed')
              setRightOpen(true)
              if (glossary) {
                glossaryReviewRequest.noteId = glossary.id
                setOpenNoteId(glossary.id)
              }
              else startStudio.mutate({ notebookId: conversationId, kind: 'glossary' }, { onSuccess: (note) => setOpenNoteId(note.id) })
            }}
            onWeakQuiz={() => {
              if (runBlocked) return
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
            <div className="mo-nb-head-tools">
              {modeSwitch}
              <ChatMenu onOpenSettings={() => setSettingsOpen(true)} onCompact={onCompact} />
            </div>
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
              onRegenerate: activeTurn || archived || runBlocked ? undefined : (question) => void send(question),
              onDiscover: archived ? undefined : (question) => openDiscover(conversationId, question),
            })}
            {hasMessages && questions.length > 0 && !activeTurn ? (
              <div className="mo-nb-followups" aria-label="建议问题">
                {questions.slice(0, 3).map((question) => (
                  <button key={question} type="button" disabled={runBlocked} onClick={() => void send(question)}>
                    <CornerDownRight aria-hidden="true" />
                    <span>{question.replaceAll('`', '')}</span>
                  </button>
                ))}
              </div>
            ) : null}
            <div className="h-6" />
            </div>
          </div>
          {!atBottom ? (
            <button type="button" className="mo-nb-jump" onClick={() => { const node = scroller.current; if (node) node.scrollTop = node.scrollHeight }}>
              <ArrowDown className="size-3.5" aria-hidden="true" />回到最新
            </button>
          ) : null}
          <div className="mo-nb-compose">
            <div className="mo-nb-compose-tools">
              <LensQuickSwitch notebookId={conversationId} archived={archived} />
              {conversation.active_turn_preference_snapshot ? (
                <p role="status">本次使用：{lensOption(conversation.active_turn_preference_snapshot.lens).label}</p>
              ) : null}
            </div>
            {runBlocked ? <p role="status">{RUN_BLOCKED_TEXT}</p> : null}
            {sendError ? <p role="alert" className="px-2 pb-1 text-xs text-[var(--mo-danger)]">{sendError}</p> : null}
            {composer({
              sendBlocked: runBlocked,
              leading: (
                <>
                  {sourceList.length > 0 ? <button
                    type="button"
                    className="ui-btn ui-btn--secondary ui-btn--icon mo-composer-plus"
                    aria-label="添加来源"
                    data-tip="添加来源：仓库 / 任务 / 网页 / 文本 / 文件"
                    onClick={() => openAddSource(conversationId, 'menu')}
                  >
                    <Plus aria-hidden="true" />
                  </button> : null}
                  <button
                    type="button"
                    className="ui-chip mo-composer-sources"
                    aria-label={`对话使用 ${enabled.length} 个来源，查看来源`}
                    onClick={() => setLeftOpen(true)}
                  >
                    <span key={enabled.length} className="mo-count-roll">{enabled.length}</span> 个来源
                    <ChevronDown aria-hidden="true" />
                  </button>
                </>
              ),
              variant: 'card',
            })}
          </div>
        </section>
        )}

        {isProposal ? (
          proposal.data ? (
            <ProposalPanel view={proposal.data} viewing={viewingStage ?? proposal.data.stage} busy={activeTurn || archived}
              onAsk={(text, opts) => void send(text, opts?.explain ? { skill: 'notebook-qa' } : {})} />
          ) : <aside className="mo-nb-col" />
        ) : rightOpen ? (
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
            onAddSource={() => openAddSource(conversationId, 'menu')}
            onCollapse={() => setRightOpen(false)}
            openNoteId={openNoteId}
            setOpenNoteId={setOpenNoteId}
          />
        ) : (
          <StudioRail
            notebookId={conversationId}
            notes={notes.data ?? []}
            enabledSources={enabled.length}
            onExpand={() => setRightOpen(true)}
            onOpenNote={(noteId) => {
              setOpenNoteId(noteId)
              setRightOpen(true)
            }}
          />
        )}
      </div>
      <AddSourceDialog
        notebookId={conversationId}
        onAdded={(source, intent) => {
          if (intent === 'review' || intent === 'scout') startResearch(intent, source)
        }}
      />
      <DiscoverSourcesDialog notebookId={conversationId} />
      <NotebookSettingsDialog notebookId={conversationId} open={settingsOpen} archived={archived} onOpenChange={setSettingsOpen} />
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
  isProposal = false,
}: {
  notebookId: string
  title: string
  rawTitle: string
  streamConnection: string
  archived: boolean
  isProposal?: boolean
}) {
  const rename = useRenameNotebook()
  const [editing, setEditing] = useState(false)
  const [value, setValue] = useState(rawTitle)
  const backTo = isProposal ? routePaths.proposals() : routePaths.agent.list()
  const backLabel = isProposal ? '返回开题' : '返回笔记本列表'
  const backTip = isProposal ? '全部开题' : '全部笔记本'
  return (
    <div className="mo-nb-head">
      <Link to={backTo} className="ui-btn ui-btn--ghost ui-btn--icon" aria-label={backLabel} data-tip={backTip} data-tip-side="bottom">
        <ArrowLeft aria-hidden="true" />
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
      {streamConnection === 'reconnecting' ? <span role="status" className="ui-tag"><RefreshCw className="size-3 animate-spin" aria-hidden="true" />正在重新连接…</span> : null}
      {archived ? <span className="ui-tag">此笔记本已归档（只读）</span> : null}
    </div>
  )
}

function ChatMenu({ onOpenSettings, onCompact }: { onOpenSettings: () => void; onCompact?: () => void }) {
  return (
    <Menu
      label="对话设置"
      items={[
        { key: 'settings', label: '学习目标与对话设置', icon: <Settings2 aria-hidden="true" />, onSelect: onOpenSettings },
        ...(onCompact ? [{ key: 'compact', label: '压缩对话上下文（/compact）', icon: <Layers aria-hidden="true" />, onSelect: onCompact }] : []),
      ]}
      trigger={(props) => (
        <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label="对话设置" {...props}>
          <MoreVertical aria-hidden="true" />
        </button>
      )}
    />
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
  if (loading) return <LoaderBlock phase="正在准备笔记本…" />
  if (!hasSources) {
    return (
      <div className="mo-nb-hero">
        <span className="mo-nb-hero-mark" aria-hidden="true"><FolderGit2 /></span>
        <h2>添加一个仓库开始学习</h2>
        <p>把 GitHub 仓库或 MO 已分析过的仓库加为来源，MO 会给出阅读路线、核心原理和调用路径，回答都能点回具体文件和代码行。</p>
        <p className="mo-nb-hero-q">这个笔记本想帮你做什么？</p>
        <div className="mo-nb-hero-actions">
          <button type="button" className="ui-btn ui-btn--primary" onClick={onAddRepo}><FolderGit2 aria-hidden="true" />从一个仓库开始学习</button>
          <button type="button" className="ui-btn ui-btn--secondary" onClick={onOpenSettings}><Lightbulb aria-hidden="true" />我想搞懂某个功能</button>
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
            <button key={question} type="button" disabled={disabled} onClick={() => onAsk(question)}>
              <CornerDownRight aria-hidden="true" />
              <span>{question.replaceAll('`', '')}</span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}
