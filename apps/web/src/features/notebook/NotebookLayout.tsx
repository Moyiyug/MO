import { ArrowDown, ArrowLeft, ChevronDown, CornerDownRight, FolderGit2, GraduationCap, Layers, Lightbulb, MessagesSquare, MoreVertical, Plus, RefreshCw, Settings2 } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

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
  useTaskOptions,
} from '@/api/notebooks'
import { HeaderPortal } from '@/app/layouts/headerSlot'
import { conversationDestination, type ConversationDestination } from '@/app/navigationContext'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { ResponsiveWorkspace, type WorkspacePanel } from '@/components/common/ResponsiveWorkspace'
import { WorkspaceHeader } from '@/components/common/WorkspaceHeader'
import { Menu } from '@/components/ui/menu'
import { LoaderBlock } from '@/components/ui/loading'
import { Segmented } from '@/components/ui/segmented'
import { AgentContextDrawer } from '@/features/agent/components/AgentContextDrawer'
import type { AgentComposerProps } from '@/features/agent/components/AgentComposer'
import type { MessageTimelineProps } from '@/features/agent/components/MessageTimeline'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import { useAgentUiStore, type SourcePreviewTarget } from '@/stores/agentUiStore'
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
import { NotebookTitleEditor } from './NotebookTitleEditor'
import { SourcesRail, StudioRail } from './NotebookRails'
import { maskTaskIds, notebookTitle } from './notebookText'
import { SourcesPanel } from './SourcesPanel'
import { StudioPanel, type ResearchAction } from './StudioPanel'
import { useChunkIndex } from './useChunkIndex'
import { useChatFollow } from './useChatFollow'
import { useStudioGeneration } from './useStudioGeneration'
import { activateWorkspacePanel, closeWorkspacePanel, initialWorkspaceSelection, resolveWorkspaceLayout, WORKSPACE_GAP, WORKSPACE_RAIL_WIDTH, type WorkspaceSelection } from './workspaceLayout'
import { useProposal } from '@/api/proposals'
import { ProposalCurrentStage, ProposalPanel, ProposalProgress } from '@/features/proposal/ProposalPanel'
import { ProposalStageRail } from '@/features/proposal/ProposalStageRail'
import { ProposalEmptyState } from '@/features/proposal/ProposalEmptyState'
import type { ProposalStage } from '@/types/proposal'

/** Typography only — no disclosure fold on chat bubbles (playtest: users hated mid-answer「展开详情»). */
const ANSWER_READABLE = true

type SkillId = 'report-critic' | 'literature-scout' | 'task-workflow' | 'notebook-qa'

interface CitationOrigin {
  target: SourcePreviewTarget
  panel: 'main' | 'right'
  selection: WorkspaceSelection
  trigger: HTMLElement
  scroll: HTMLElement | null
  top: number
  width: number
  offset: number
}

// offsetTop uses layout coordinates, even while a reopened message is animating.
function layoutTop(node: HTMLElement): number {
  let top = 0
  for (let current: HTMLElement | null = node; current; ) {
    top += current.offsetTop
    const parent: Element | null = current.offsetParent
    current = parent instanceof HTMLElement ? parent : null
  }
  return top
}

export interface NotebookLayoutProps {
  conversationId: string
  conversation: Conversation
  destination?: ConversationDestination
  messages: ConversationMessage[]
  streamConnection: string
  completedReplyId?: string
  archived: boolean
  activeTurn: boolean
  evidenceTaskIds: Record<string, string>
  onEvidence: (evidenceId: string) => void
  composer: (extra: Partial<AgentComposerProps>) => ReactNode
  timeline: (extra: Partial<MessageTimelineProps>) => ReactNode
  /** Manual compaction from the chat menu (same as typing /compact). */
  onCompact?: () => void
}

export function NotebookLayout(props: NotebookLayoutProps) {
  return <NotebookWorkspace key={props.conversationId} {...props} />
}

function NotebookWorkspace({
  conversationId,
  conversation,
  destination = conversationDestination(conversation.kind),
  messages,
  streamConnection,
  completedReplyId,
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
  const guidedOn = Boolean(settings.data?.guided)
  const [visitedGuided, setVisitedGuided] = useState(false)
  if (guidedOn && !visitedGuided) setVisitedGuided(true)
  const setGuided = (on: boolean) => {
    if (!settings.data || on === guidedOn || runBlocked) return
    patchSettings.mutate({ guided: on, expected_revision: settings.data.revision })
  }
  const openSourcePreview = useAgentUiStore((state) => state.openSourcePreview)
  const closeSourcePreview = useAgentUiStore((state) => state.closeSourcePreview)
  const openAddSource = useAgentUiStore((state) => state.openAddSource)
  const openDiscover = useAgentUiStore((state) => state.openDiscover)
  const [selection, setSelection] = useState(initialWorkspaceSelection)
  const sourcePreview = useAgentUiStore((state) => state.sourcePreview)
  const gridRef = useRef<HTMLDivElement>(null)
  const panelButtons = useRef<Partial<Record<WorkspacePanel, HTMLButtonElement | null>>>({})
  const returnToChat = useRef<HTMLElement | null>(null)
  const [origin, setCitationOrigin] = useState<CitationOrigin | null>(null)
  const citationOrigin = origin?.target === sourcePreview ? origin : null
  const restoreCitation = useRef<CitationOrigin | null>(null)
  const resizeFocus = useRef<WorkspacePanel | null>(null)
  const [space, setSpace] = useState({ viewport: 0, available: 0 })
  useLayoutEffect(() => {
    const grid = gridRef.current
    if (!grid) return

    let measured: typeof space | undefined
    const measure = () => {
      const style = getComputedStyle(grid)
      const viewport = document.documentElement.clientWidth || window.innerWidth
      const available = grid.clientWidth - parseFloat(style.paddingLeft || '0') - parseFloat(style.paddingRight || '0')
      if (measured?.viewport === viewport && measured.available === available) return
      const focused = document.activeElement?.closest<HTMLElement>('[data-workspace-panel]')
      if (focused && grid.contains(focused)) resizeFocus.current = focused.dataset.workspacePanel as WorkspacePanel
      measured = { viewport, available }
      setSpace(measured)
    }
    measure()
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(measure) : undefined
    observer?.observe(grid)
    window.addEventListener('resize', measure)
    return () => {
      observer?.disconnect()
      window.removeEventListener('resize', measure)
    }
  }, [])

  useEffect(() => {
    const shell = gridRef.current?.closest<HTMLElement>('.m3-shell')
    const viewport = window.visualViewport
    if (!shell || !viewport) return

    const resize = () => {
      const keyboardLikely = viewport.scale === 1 && window.innerHeight - viewport.height > 120
      shell.toggleAttribute('data-workspace-keyboard', keyboardLikely)
      if (viewport.scale === 1 && viewport.height < window.innerHeight) {
        shell.style.setProperty('--workspace-visible-height', `${viewport.height}px`)
      } else {
        shell.style.removeProperty('--workspace-visible-height')
      }
    }
    resize()
    viewport.addEventListener('resize', resize)
    return () => {
      viewport.removeEventListener('resize', resize)
      shell.removeAttribute('data-workspace-keyboard')
      shell.style.removeProperty('--workspace-visible-height')
    }
  }, [])

  const showPanel = useCallback((panel: WorkspacePanel) => {
    setSelection((previous) => activateWorkspacePanel(previous, panel))
  }, [])
  const showSideFromMain = useCallback((panel: 'left' | 'right') => {
    const focused = document.activeElement
    if (focused instanceof HTMLElement && focused.closest('#workspace-main')) {
      returnToChat.current = focused
      panelButtons.current[panel]?.focus({ preventScroll: true })
    }
    showPanel(panel)
  }, [showPanel])
  useEffect(() => useAgentUiStore.subscribe((next, previous) => {
    if (next.sourcePreview !== previous.sourcePreview && next.sourcePreview?.notebookId === conversationId) {
      showPanel('left')
    }
  }), [conversationId, showPanel])
  const closePanel = (panel: 'left' | 'right') => {
    setSelection((previous) => closeWorkspacePanel(previous, panel))
    panelButtons.current[panel]?.focus({ preventScroll: true })
  }
  const [settingsOpen, setSettingsOpen] = useState(false)
  const settingsTrigger = useRef<HTMLElement | null>(null)
  function openSettings(trigger?: HTMLElement) {
    const focused = document.activeElement
    settingsTrigger.current = trigger ?? (focused instanceof HTMLElement ? focused : null)
    setSettingsOpen(true)
  }
  const [exportOpen, setExportOpen] = useState(false)
  const [createTaskOpen, setCreateTaskOpen] = useState(false)
  const [openNoteId, setOpenNoteId] = useState<string | null>(null)
  const [sendError, setSendError] = useState<string | null>(null)
  const isProposal = destination === 'proposal'
  const readerOpen = sourcePreview?.notebookId === conversationId
  const layout = resolveWorkspaceLayout(space.viewport, space.available, selection, readerOpen, openNoteId !== null)
  const leftVisible = layout.panels.includes('left')
  const mainVisible = layout.panels.includes('main')
  const rightVisible = layout.panels.includes('right')
  const leftRail = !isProposal && layout.leftRail
  const rightRail = !isProposal && layout.rightRail
  const columns = [
    leftVisible && !layout.compact ? `${layout.leftWidth}px` : leftRail ? `${WORKSPACE_RAIL_WIDTH}px` : null,
    'minmax(0, 1fr)',
    rightVisible && !layout.compact ? `${layout.rightWidth}px` : rightRail ? `${WORKSPACE_RAIL_WIDTH}px` : null,
  ].filter(Boolean).join(' ')
  useLayoutEffect(() => {
    const previous = resizeFocus.current
    resizeFocus.current = null
    const visible = { left: leftVisible, main: mainVisible, right: rightVisible }
    if (previous && !visible[previous]) panelButtons.current[previous]?.focus({ preventScroll: true })
  }, [leftVisible, mainVisible, rightVisible, space])

  useLayoutEffect(() => {
    if (!mainVisible || selection.active !== 'main') return
    const trigger = returnToChat.current
    returnToChat.current = null
    if (trigger?.isConnected) trigger.focus({ preventScroll: true })
  }, [mainVisible, selection.active])

  const { scroller, following, onScroll, jumpToLatest } = useChatFollow(!guidedOn && mainVisible)
  useLayoutEffect(() => {
    const origin = restoreCitation.current
    if (!origin || readerOpen || selection.active !== origin.panel) return
    restoreCitation.current = null
    const { scroll, trigger, offset, top, width } = origin
    if (trigger.isConnected) {
      if (scroll?.isConnected) {
        scroll.scrollTop = scroll.clientWidth === width
          ? top
          : layoutTop(trigger) - layoutTop(scroll) - offset
      }
      trigger.focus({ preventScroll: true })
    } else {
      panelButtons.current[origin.panel]?.focus({ preventScroll: true })
    }
  }, [readerOpen, selection.active])

  const returnFromSource = () => {
    if (!citationOrigin) return
    restoreCitation.current = citationOrigin
    setCitationOrigin(null)
    closeSourcePreview()
    setSelection(activateWorkspacePanel(citationOrigin.selection, citationOrigin.panel))
  }
  const proposal = useProposal(conversationId, isProposal, isProposal && activeTurn)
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
  const generation = useStudioGeneration(
    conversationId, notes.data ?? [], enabled.length, archived || runBlocked,
    notes.isSuccess && !notes.isFetching && !notes.isPlaceholderData,
  )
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
      const target = { notebookId: conversationId, sourceId, highlightRef: ref.includes('.') ? ref : null }
      const trigger = document.activeElement
      const panel = trigger?.closest<HTMLElement>('[data-workspace-panel]')?.dataset.workspacePanel
      if (trigger instanceof HTMLElement && (panel === 'main' || panel === 'right')) {
        const scroll = trigger.closest<HTMLElement>('.mo-nb-chat-scroll, .mo-guided-main, .mo-guided-start, .mo-guided-preview, .mo-guided-summary, .mo-nb-col-body')
        setCitationOrigin({
          target, panel, selection, trigger, scroll,
          top: scroll?.scrollTop ?? 0,
          width: scroll?.clientWidth ?? 0,
          offset: scroll ? layoutTop(trigger) - layoutTop(scroll) - scroll.scrollTop : 0,
        })
        panelButtons.current.left?.focus({ preventScroll: true })
      } else {
        setCitationOrigin(null)
      }
      showPanel('left')
      openSourcePreview(target)
    },
    [chunks, conversationId, openSourcePreview, selection, showPanel],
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
      onOpenSettings={() => openSettings()}
      onAsk={(question) => void send(question)}
      onOpenRef={openRef}
      disabled={activeTurn || archived || runBlocked}
    />
  )

  return (
    <div className={`mo-nb-page${isProposal ? ' m3-proposal-workspace' : ' m3-notebook-workspace'}`}>
      <div className="sr-only" role="status" aria-label="回复进度">
        {completedReplyId ? <span key={completedReplyId}>回复已完成。</span> : null}
      </div>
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
      {isProposal && proposal.data ? <ProposalCurrentStage view={proposal.data} visiblePanels={layout.panels} onOpen={(panel) => {
        setViewingStage(null)
        panelButtons.current[panel]?.focus({ preventScroll: true })
        showPanel(panel)
      }} /> : null}
      {isProposal && proposal.isError ? <ActionFeedback state={proposal.data ? 'stale' : 'read-error'}
        description={proposal.data ? '仍显示上次读取的开题进度。' : '无法读取开题进度。'}
        action={<button type="button" className="m3-btn m3-btn--outlined" disabled={proposal.isFetching}
          onClick={() => void refetchProposal()}>重试</button>} /> : null}
      <ResponsiveWorkspace
        labels={{ left: isProposal ? '进度' : '来源', main: isProposal ? '讨论' : guidedOn ? '引导学习' : '对话', right: isProposal ? '契约' : 'Studio' }}
        visiblePanels={layout.panels}
        gridRef={gridRef}
        gridStyle={{ gridTemplateColumns: columns, gap: WORKSPACE_GAP }}
        panelButtons={panelButtons}
        onSelect={(panel) => {
          if (panel !== 'main' && layout.panels.includes(panel) && !layout.compact) closePanel(panel)
          else showPanel(panel)
        }}
        rails={{
          left: leftRail ? (
            <SourcesRail
              sources={sourceList}
              onExpand={() => showPanel('left')}
              onAdd={() => openAddSource(conversationId, 'menu')}
              onOpenSource={(source) => {
                showPanel('left')
                openSourcePreview({ notebookId: conversationId, sourceId: source.id })
              }}
            />
          ) : null,
          right: rightRail ? (
            <StudioRail
              notebookId={conversationId}
              notes={notes.data ?? []}
              enabledSources={enabled.length}
              generation={generation}
              onExpand={() => showPanel('right')}
              onOpenNote={(noteId) => {
                setOpenNoteId(noteId)
                showPanel('right')
              }}
            />
          ) : null,
        }}
        panels={{
          left: isProposal ? (
            proposal.data ? (
              <ProposalStageRail key={conversationId} view={proposal.data} viewing={viewingStage ?? proposal.data.stage}
                onView={setViewingStage} busy={activeTurn || archived || runBlocked}>
                <ProposalProgress view={proposal.data} viewing={viewingStage ?? proposal.data.stage} busy={activeTurn || archived || runBlocked}
                  onReturnCurrent={() => setViewingStage(null)}
                  onAsk={(text, opts) => void send(text, opts?.explain ? { skill: 'notebook-qa' } : {})} />
              </ProposalStageRail>
            ) : <aside className="mo-nb-col">{proposal.isPending ? <LoaderBlock phase="正在读取开题进度" /> : null}</aside>
          ) : (
            <SourcesPanel
              notebookId={conversationId}
              sources={sourceList}
              loading={sources.isLoading}
              failed={sources.isError}
              hasData={sources.data !== undefined}
              onRetry={() => void sources.refetch()}
              chunks={chunks}
              onAsk={(question) => void send(question)}
              onCollapse={() => closePanel('left')}
              returnToOrigin={citationOrigin ? {
                label: citationOrigin.panel === 'right' ? '返回Studio' : guidedOn ? '返回引导学习' : '返回对话',
                onReturn: returnFromSource,
              } : undefined}
            />
          ),
          main: <>
          {visitedGuided || guidedOn ? (
            <GuidedLearningView
              active={guidedOn}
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
              onOpenSettings={() => openSettings()}
              onReviewCards={() => {
                if (runBlocked) return
                const glossary = (notes.data ?? []).find((note) => note.kind === 'glossary' && note.status !== 'failed')
                showSideFromMain('right')
                if (glossary) {
                  glossaryReviewRequest.noteId = glossary.id
                  setOpenNoteId(glossary.id)
                }
                else generation.run('glossary', { onStarted: (note) => setOpenNoteId(note.id) })
              }}
              onWeakQuiz={() => {
                if (runBlocked) return
                showSideFromMain('right')
                generation.run('quiz', {
                  focus: '重点考我在引导学习里答错或跳过的概念',
                  onStarted: (note) => setOpenNoteId(note.id),
                })
              }}
            />
          ) : null}
          {!guidedOn ? (
          <section className="mo-nb-chat" aria-label="对话">
            <header className="mo-nb-col-head mo-nb-chat-head">
              <h2>{isProposal ? '讨论' : '对话'}</h2>
              <div className="mo-nb-head-tools">
                {modeSwitch}
                <ChatMenu onOpenSettings={openSettings} onCompact={onCompact} />
              </div>
            </header>
            <div ref={scroller} className="mo-nb-chat-scroll" onScroll={onScroll} tabIndex={0}>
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
                renderAssistantDraft: (content) => (
                  <NotebookMarkdown content={content} chunks={chunks} className="mo-msg-prose" pending />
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
            {!following ? (
              <button type="button" className="mo-nb-jump" onClick={jumpToLatest}>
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
              {sendError ? <ActionFeedback state="submit-error" description={sendError} /> : null}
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
                      onClick={(event) => {
                        returnToChat.current = event.currentTarget
                        panelButtons.current.left?.focus({ preventScroll: true })
                        showPanel('left')
                      }}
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
          ) : null}
          </>,
          right: isProposal ? (
            proposal.data ? (
              <ProposalPanel key={conversationId} view={proposal.data} viewing={viewingStage ?? proposal.data.stage} busy={activeTurn || archived || runBlocked}
                onAsk={(text, opts) => void send(text, opts?.explain ? { skill: 'notebook-qa' } : {})} />
            ) : <aside className="mo-nb-col" />
          ) : (
            <StudioPanel
              notebookId={conversationId}
              notes={notes.data ?? []}
              generation={generation}
              notesLoading={notes.isLoading}
              notesFailed={notes.isError}
              notesLoaded={notes.data !== undefined}
              sourceSnapshot={sources.isSuccess && !sources.isFetching
                ? { ids: sourceList.map((source) => source.id), updatedAt: sources.dataUpdatedAt }
                : undefined}
              onRetryNotes={() => void notes.refetch()}
              onInspectSources={() => {
                closeSourcePreview()
                showPanel('left')
                void sources.refetch()
              }}
              enabledSources={enabled.length}
              chunks={chunks}
              busy={activeTurn || archived}
              onAsk={(question) => void send(question)}
              onOpenRef={openRef}
              onEvidence={onEvidence}
              onResearch={(action) => startResearch(action)}
              onOpenSettings={() => openSettings()}
              onAddSource={() => openAddSource(conversationId, 'menu')}
              onCollapse={() => closePanel('right')}
              openNoteId={openNoteId}
              setOpenNoteId={(noteId) => {
                setOpenNoteId(noteId)
                if (noteId) showPanel('right')
              }}
            />
          ),
        }}
      />
      <AddSourceDialog
        notebookId={conversationId}
        onAdded={(source, intent) => {
          if (intent === 'review' || intent === 'scout') startResearch(intent, source)
        }}
      />
      <DiscoverSourcesDialog notebookId={conversationId} />
      <NotebookSettingsDialog notebookId={conversationId} open={settingsOpen} archived={archived} onOpenChange={setSettingsOpen} returnFocusRef={settingsTrigger} />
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
  const editTrigger = useRef<HTMLButtonElement>(null)
  const navigate = useNavigate()
  const { state } = useLocation()
  const backTo = isProposal ? routePaths.proposals() : routePaths.agent.list()
  const backLabel = isProposal ? '返回开题' : '返回笔记本列表'
  const backTip = isProposal ? '全部开题' : '全部笔记本'
  return (
    <WorkspaceHeader
      className="mo-nb-head"
      titleClassName="mo-nb-title"
      titleHint={title}
      leading={<Link
        to={backTo}
        onClick={(event) => {
          if (!state?.returnToPreviousEntry || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
          event.preventDefault()
          void navigate(-1)
        }}
        className="ui-btn ui-btn--ghost ui-btn--icon"
        aria-label={backLabel}
        data-tip={backTip}
        data-tip-side="bottom"
      >
        <ArrowLeft aria-hidden="true" />
      </Link>}
      title={editing ? title : (
        <button ref={editTrigger} type="button" disabled={archived} onClick={() => setEditing(true)}>{title}</button>
      )}
      titleEditor={editing ? (
        <NotebookTitleEditor
          key={notebookId}
          title={rawTitle || title}
          label="笔记本名称"
          failure="笔记本名称没有保存"
          onSave={(next, callbacks) => rename.mutate({ notebookId, title: next }, callbacks)}
          onClose={() => {
            setEditing(false)
            requestAnimationFrame(() => editTrigger.current?.focus({ preventScroll: true }))
          }}
        />
      ) : null}
      actions={(
        <>
          {streamConnection === 'reconnecting' ? <span role="status" className="ui-tag"><RefreshCw className="size-3 animate-spin" aria-hidden="true" />正在重新连接…</span> : null}
          {archived ? <span className="ui-tag">此笔记本已归档（只读）</span> : null}
        </>
      )}
    />
  )
}

function ChatMenu({ onOpenSettings, onCompact }: { onOpenSettings: (trigger?: HTMLElement) => void; onCompact?: () => void }) {
  const trigger = useRef<HTMLButtonElement>(null)
  return (
    <Menu
      label="对话设置"
      items={[
        { key: 'settings', label: '学习目标与对话设置', icon: <Settings2 aria-hidden="true" />, onSelect: () => onOpenSettings(trigger.current ?? undefined) },
        ...(onCompact ? [{ key: 'compact', label: '压缩对话上下文（/compact）', icon: <Layers aria-hidden="true" />, onSelect: onCompact }] : []),
      ]}
      trigger={(props) => (
        <button ref={trigger} type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label="对话设置" {...props}>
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
