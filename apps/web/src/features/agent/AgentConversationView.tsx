import { useInfiniteQuery } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'

import {
  conversationKeys,
  fetchConversationMessages,
  useConversation,
  useSubmitConversationMessage,
} from '@/api/conversations'
import type { ConversationDestination } from '@/app/navigationContext'
import { Button } from '@/components/ui/button'
import { BrandLoader, LoaderBlock, PhaseText, Skeleton } from '@/components/ui/loading'
import { usePhaseCycle } from '@/components/ui/usePhaseCycle'
import { useAgentUiStore } from '@/stores/agentUiStore'
import { MESSAGE_LIST_QUERY_CONSTRAINTS, type ConversationEvent } from '@/types/agent'
import type { ApprovalStatus, ConversationMessage } from '@/types/agent'

import { approvalCardFromWaitingEvent, type ToolCardModel } from './presentationModels'
import { useConversationStream } from './stream/useConversationStream'
import { AgentComposer } from './components/AgentComposer'
import { NotebookLayout } from '@/features/notebook/NotebookLayout'
import { AgentErrorCard } from './components/AgentErrorCard'
import { ApprovalCard } from './components/ApprovalCard'
import { ApprovalModal } from './components/ApprovalModal'
import { MessageTimeline } from './components/MessageTimeline'
import { ThinkingLevelPicker } from './components/ThinkingLevelPicker'
import { useConversationMemoryLayer } from './memory/useConversationMemoryLayer'
import { ConversationMemoryStatus } from './memory/ConversationMemoryStatus'

function parseCursor(cursor: string | null): number | undefined {
  if (cursor === null || !/^\d+$/.test(cursor)) return undefined
  const parsed = Number(cursor)
  return Number.isSafeInteger(parsed) ? parsed : undefined
}

function tailPageStart(lastMessageSeq: number): number {
  const pageSize = MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max
  if (lastMessageSeq <= pageSize) return 0
  return Math.floor((lastMessageSeq - 1) / pageSize) * pageSize
}

function genericToolCardFromEvent(id: string, event: ConversationEvent): ToolCardModel {
  const status = event.event_type === 'tool.proposed' ? 'proposed'
    : event.event_type === 'tool.running' ? 'running'
      : event.event_type === 'tool.completed' ? 'completed'
        : 'failed'
  return {
    id,
    label: '受控研究能力',
    status,
    summary: status === 'completed'
      ? '服务端已记录这项研究能力的处理结果。'
      : status === 'failed'
        ? '这项研究能力未能完成；请以服务端状态为准。'
        : 'Agent 正在通过受控接口处理这项研究请求。',
    nextAction: null,
    taskId: null,
    evidenceIds: [],
    technicalMetadata: {},
  }
}

export interface AgentConversationViewProps {
  conversationId: string
  destination?: ConversationDestination
}

export function AgentConversationView({ conversationId, destination }: AgentConversationViewProps) {
  const conversation = useConversation(conversationId)
  const submitMessage = useSubmitConversationMessage()
  const refetchConversation = conversation.refetch
  const stream = useConversationStream(conversationId)
  const detailEventSeq = conversation.data?.last_event_seq ?? 0
  const lastConversationRefetchSeq = useRef(0)
  const [resolvedApprovals, setResolvedApprovals] = useState<
    Record<string, Exclude<ApprovalStatus, 'waiting_user'>>
  >({})
  const closeContext = useAgentUiStore((state) => state.closeContext)
  const openContext = useAgentUiStore((state) => state.openContext)
  const setDraft = useAgentUiStore((state) => state.setDraft)
  const handoff = useAgentUiStore((state) => state.handoffs[conversationId])
  const beginHandoff = useAgentUiStore((state) => state.beginHandoff)
  const acceptHandoff = useAgentUiStore((state) => state.acceptHandoff)
  const failHandoff = useAgentUiStore((state) => state.failHandoff)
  const clearHandoff = useAgentUiStore((state) => state.clearHandoff)
  const initialMessageCursor = tailPageStart(conversation.data?.last_message_seq ?? 0)
  const messagePages = useInfiniteQuery({
    queryKey: [...conversationKeys.messages(conversationId), 'timeline', initialMessageCursor],
    queryFn: ({ pageParam }) => fetchConversationMessages(conversationId, {
      limit: MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max,
      cursor: pageParam,
    }),
    initialPageParam: initialMessageCursor,
    getPreviousPageParam: (_page, _allPages, firstPageParam) => {
      const first = firstPageParam ?? 0
      if (first <= 0) return undefined
      return Math.max(0, first - MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max)
    },
    getNextPageParam: (page, _allPages, currentPageParam, allPageParams) => {
      const next = parseCursor(page.next_cursor)
      const current = currentPageParam ?? 0
      if (next === undefined || next <= current) return undefined
      const visited = new Set(allPageParams.map((value) => value ?? 0))
      return visited.has(next) ? undefined : next
    },
    enabled: Boolean(conversation.data),
  })

  useEffect(() => {
    lastConversationRefetchSeq.current = 0
    return closeContext
  }, [conversationId, closeContext])

  useEffect(() => {
    if (stream.lifecycle.statusSeq <= lastConversationRefetchSeq.current) return
    if (stream.lifecycle.statusSeq <= detailEventSeq) return
    lastConversationRefetchSeq.current = stream.lifecycle.statusSeq
    void Promise.resolve(refetchConversation()).catch(() => undefined)
  }, [conversationId, detailEventSeq, refetchConversation, stream.lifecycle.statusSeq])

  const messages = useMemo(() => {
    const byId = new Map<string, ConversationMessage>()
    for (const message of messagePages.data?.pages.flatMap((page) => page.items) ?? []) {
      if (!byId.has(message.id)) byId.set(message.id, message)
    }
    return [...byId.values()].sort(
      (left, right) => left.seq - right.seq || left.id.localeCompare(right.id),
    )
  }, [messagePages.data])
  const handoffReconciled = Boolean(
    handoff && messages.some(
      (message) =>
        message.role === 'user' &&
        message.idempotency_key === handoff.idempotencyKey,
    ),
  )

  useEffect(() => {
    if (handoffReconciled) clearHandoff(conversationId)
  }, [clearHandoff, conversationId, handoffReconciled])
  const evidenceTaskIds = useMemo(() => {
    const mapping: Record<string, string> = {}
    for (const message of messages) {
      if (!message.task_id) continue
      for (const evidenceId of message.evidence_ids) mapping[evidenceId] = message.task_id
    }
    return mapping
  }, [messages])
  const archived = conversation.data?.status === 'archived'
  const freshLifecycle = stream.lifecycle.seq > detailEventSeq ? stream.lifecycle : null
  const authoritativeWaitingSeq = freshLifecycle?.phase === 'waiting'
    ? freshLifecycle.seq
    : !freshLifecycle && conversation.data?.status === 'waiting_user'
      ? detailEventSeq
      : null
  const eventApproval = authoritativeWaitingSeq !== null
    ? Object.values(stream.approvalEvents)
        .filter((event) => event.seq === authoritativeWaitingSeq)
        .map(approvalCardFromWaitingEvent)
        .find((approval) => approval !== null) ?? null
    : null
  const toCardModel = (item: NonNullable<typeof conversation.data>['pending_approval']) => item
    ? {
        approvalId: item.id,
        conversationId,
        status: item.status,
        reason: item.reason,
        impact: item.impact,
        requiredAction: item.required_action,
        risk: item.risk,
        actionTitle: item.action_title ?? null,
        details: item.details ?? [],
      }
    : null
  const detailApprovals = (conversation.data?.pending_approvals?.length
    ? conversation.data.pending_approvals
    : conversation.data?.pending_approval ? [conversation.data.pending_approval] : []
  ).map(toCardModel).filter((item): item is NonNullable<typeof item> => item !== null)
  const detailApproval = detailApprovals.length ? detailApprovals[detailApprovals.length - 1] : null
  const latestApproval = eventApproval ?? detailApproval
  const approvalRestoring = authoritativeWaitingSeq !== null && latestApproval === null
  const approval = latestApproval
    ? { ...latestApproval, status: (resolvedApprovals[latestApproval.approvalId] as ApprovalStatus | undefined) ?? latestApproval.status }
    : null
  // Every still-pending approval, oldest first, goes to the blocking modal; the stream keeps a compact record.
  const approvalQueue = archived ? [] : [...detailApprovals, ...(eventApproval ? [eventApproval] : [])]
    .filter((item, index, all) => all.findIndex((other) => other.approvalId === item.approvalId) === index)
    .map((item) => ({ ...item, status: (resolvedApprovals[item.approvalId] as ApprovalStatus | undefined) ?? item.status }))
    .filter((item) => item.status === 'waiting_user')
  const resolveApproval = (approvalId: string, status: 'approved' | 'rejected') =>
    setResolvedApprovals((current) => ({ ...current, [approvalId]: status }))
  const persistedToolCallIds = new Set(
    messages.flatMap((message) => message.role === 'tool' && message.tool_call_id ? [message.tool_call_id] : []),
  )
  const toolCards = Object.entries(stream.toolEvents)
    .filter(([id]) => !persistedToolCallIds.has(id))
    .map(([id, event]) => genericToolCardFromEvent(id, event))
  const latestUserMessage = [...messages]
    .reverse()
    .find((message) => message.role === 'user')
  const activeTurn = archived
    ? false
    : freshLifecycle
      ? freshLifecycle.phase === 'waiting' || freshLifecycle.phase === 'active'
      : conversation.data?.status === 'responding' || conversation.data?.status === 'waiting_user'
  const turnFailed = !archived && (freshLifecycle
    ? freshLifecycle.phase === 'failed'
    : conversation.data?.status === 'failed')
  const failurePresentation = freshLifecycle?.phase === 'failed'
    ? stream.failure
    : conversation.data?.failure
  const liveTurnId = conversation.data?.active_turn_id ?? latestUserMessage?.turn_id ?? null
  const liveReasoning = liveTurnId ? (stream.reasoningByTurn?.[liveTurnId]?.length ?? 0) > 0 : false
  const hasAssistantDraft = Object.values(stream.draftByTurn).some(
    (content) => content.trim().length > 0,
  )
  const showProcessing =
    activeTurn &&
    !approval &&
    !approvalRestoring &&
    !hasAssistantDraft &&
    toolCards.length === 0 &&
    !liveReasoning &&
    handoff?.status !== 'submitting'

  const memory = useConversationMemoryLayer(conversationId, messages, activeTurn || archived)

  const retryHandoff = async () => {
    if (!handoff || handoff.status !== 'failed' || submitMessage.isPending) return
    beginHandoff({ ...handoff, status: 'submitting' })
    try {
      await submitMessage.mutateAsync({
        conversationId,
        payload: {
          content: handoff.content,
          idempotency_key: handoff.idempotencyKey,
        },
      })
      acceptHandoff(conversationId)
    } catch {
      failHandoff(conversationId)
    }
  }

  if (conversation.isLoading) {
    return <div className="flex h-full min-h-0 items-center justify-center"><LoaderBlock phase="正在打开笔记本…" /></div>
  }
  if (!conversation.data) {
    return (
      <div className="mx-auto max-w-xl p-6">
        <div role="alert" className="mo-blueprint-panel space-y-4 border-m3-error-line p-5">
          <h1 className="font-semibold">笔记本暂时无法加载</h1>
          <p className="text-sm text-[var(--mo-ink-muted)]">没有展示服务端技术详情。你可以安全重试。</p>
          <Button type="button" variant="outline" aria-label="重试加载会话" onClick={() => void conversation.refetch()}><RefreshCw aria-hidden="true" />重试</Button>
        </div>
      </div>
    )
  }

  return (
    <NotebookLayout
      conversationId={conversationId}
      conversation={conversation.data}
      destination={destination}
      messages={messages}
      streamConnection={stream.connection}
      completedReplyId={stream.completedMessageId}
      archived={archived}
      activeTurn={activeTurn}
      onEvidence={(evidenceId) => openContext({ kind: 'evidence', id: evidenceId })}
      evidenceTaskIds={evidenceTaskIds}
      onCompact={archived ? undefined : memory.compact}
      composer={(extra) => (
        <AgentComposer
          conversationId={conversationId}
          activeTurn={activeTurn}
          archived={archived}
          scenarioSelection={false}
          onSlashCommand={memory.handleSlash}
          placeholder={destination === 'proposal' ? '继续讨论你的研究想法' : '就勾选的来源提问，例如：核心方法是怎么工作的？'}
          toolbarExtra={archived ? null : (
            <ThinkingLevelPicker
              conversationId={conversationId}
              hasHistory={messages.some((message) => message.role === 'assistant')}
              disabled={activeTurn}
            />
          )}
          {...extra}
        />
      )}
      timeline={(extra) => (
        <>
          {messagePages.hasPreviousPage ? (
            <div className="flex justify-center px-4 pt-4">
              <Button type="button" variant="outline" size="sm" disabled={messagePages.isFetchingPreviousPage} onClick={() => void messagePages.fetchPreviousPage()}>
                {messagePages.isFetchingPreviousPage ? '正在加载…' : '加载更早消息'}
              </Button>
            </div>
          ) : null}
          {messagePages.isLoading ? <p role="status" className="mo-thread-wrap py-10 text-sm text-[var(--mo-ink-muted)]">正在加载消息…</p> : null}
          {messagePages.isError ? <div role="alert" className="mo-thread-wrap py-8"><p>消息暂时无法加载。</p><Button className="mt-3" type="button" size="sm" variant="outline" onClick={() => void messagePages.refetch()}>重试加载消息</Button></div> : null}
          {!messagePages.isLoading && !messagePages.isError ? (
            <MessageTimeline
              messages={messages}
              draftByTurn={stream.draftByTurn}
              reasoningByTurn={stream.reasoningByTurn}
              liveToolCards={toolCards}
              activeTurnId={activeTurn || toolCards.length > 0 ? liveTurnId : null}
              handoff={handoffReconciled ? undefined : handoff}
              onRetryHandoff={() => void retryHandoff()}
              handoffRetrying={submitMessage.isPending}
              onEvidenceClick={(evidenceId) => openContext({ kind: 'evidence', id: evidenceId })}
              beforeMessage={memory.beforeMessage}
              afterMessage={memory.afterMessage}
              {...extra}
            />
          ) : null}
          <ConversationMemoryStatus state={memory.status} />
          {messagePages.hasNextPage ? (
            <div className="flex justify-center px-4 pb-6">
              <Button type="button" variant="outline" size="sm" disabled={messagePages.isFetchingNextPage} onClick={() => void messagePages.fetchNextPage()}>
                {messagePages.isFetchingNextPage ? '正在加载…' : '加载更多消息'}
              </Button>
            </div>
          ) : null}
          {approvalRestoring ? (
            <p role="status" aria-label="正在恢复审批信息…" className="mo-thread-wrap pt-3 text-sm text-[var(--mo-ink-muted)]">正在恢复审批信息…</p>
          ) : null}
          {approval && approval.status !== 'waiting_user' ? <div className="mo-thread-wrap pt-3"><ApprovalCard approval={approval} onResolved={resolveApproval} /></div> : null}
          {approvalQueue.length > 0 ? (
            <p role="status" className="mo-thread-wrap mo-approval-pending-line pt-3">
              <span className="mo-approval-pending-dot" aria-hidden />
              等待你的审批{approvalQueue[0].actionTitle ? `：${approvalQueue[0].actionTitle}` : ''}
              {approvalQueue.length > 1 ? `（共 ${approvalQueue.length} 项）` : ''}
            </p>
          ) : null}
          <ApprovalModal queue={approvalQueue} onResolved={resolveApproval} />
          {showProcessing && !messagePages.isLoading && !messagePages.isError ? (
            <AgentProcessing />
          ) : null}
          {turnFailed ? (
            <div className="mo-thread-wrap pt-4">
              <AgentErrorCard
                error={failurePresentation ? {
                  code: failurePresentation.error_code,
                  message: failurePresentation.message,
                  resolution: failurePresentation.resolution,
                  retryable: failurePresentation.retryable,
                } : {
                  code: 'AGENT_TURN_FAILED',
                  message: '本轮研究未能完成。',
                  resolution: '请刷新会话并查看当前审计状态；未知失败不会自动重试。',
                  retryable: false,
                }}
                onRecover={
                  failurePresentation?.retryable && latestUserMessage
                    ? () => setDraft(conversationId, latestUserMessage.content)
                    : undefined
                }
                recoverLabel="编辑后再次发送"
              />
            </div>
          ) : null}
        </>
      )}
    />
  )
}

const PROCESSING_PHASES = ['读取来源…', '整理要点…', '核对引用…']

/** Waiting for the first token (AUDIT §4.1): the MO mark thinking + phase text with a sheen + an answer-shaped skeleton. */
function AgentProcessing() {
  const phase = usePhaseCycle(PROCESSING_PHASES, true, 3200)
  return (
    <div role="status" aria-label="Agent 正在处理请求" className="mo-agent-processing mo-thread-wrap">
      <PhaseText className="mo-thinking" text={phase} leading={<BrandLoader size={32} label="MO 正在思考" className="mo-thinking-mark" />} />
      <Skeleton shape="answer" className="mo-processing-skel" />
    </div>
  )
}
