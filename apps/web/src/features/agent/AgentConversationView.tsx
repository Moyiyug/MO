import { useInfiniteQuery } from '@tanstack/react-query'
import { Archive, LoaderCircle, RefreshCw, ShieldCheck } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'

import { conversationKeys, fetchConversationMessages, useConversation } from '@/api/conversations'
import { Button } from '@/components/ui/button'
import { useAgentUiStore } from '@/stores/agentUiStore'
import { MESSAGE_LIST_QUERY_CONSTRAINTS, type ConversationEvent } from '@/types/agent'
import type { ApprovalStatus, ConversationMessage } from '@/types/agent'

import { approvalCardFromWaitingEvent, type ToolCardModel } from './presentationModels'
import { useConversationStream } from './stream/useConversationStream'
import { AgentComposer } from './components/AgentComposer'
import { AgentContextDrawer } from './components/AgentContextDrawer'
import { AgentErrorCard } from './components/AgentErrorCard'
import { ApprovalCard } from './components/ApprovalCard'
import { MessageTimeline } from './components/MessageTimeline'
import { ToolCallCard } from './components/ToolCallCard'
import { safeBusinessText } from './toolPresentation'

function parseCursor(cursor: string | null): number | undefined {
  if (cursor === null || !/^\d+$/.test(cursor)) return undefined
  const parsed = Number(cursor)
  return Number.isSafeInteger(parsed) ? parsed : undefined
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

export interface AgentConversationViewProps { conversationId: string }

export function AgentConversationView({ conversationId }: AgentConversationViewProps) {
  const conversation = useConversation(conversationId)
  const refetchConversation = conversation.refetch
  const stream = useConversationStream(conversationId)
  const detailEventSeq = conversation.data?.last_event_seq ?? 0
  const lastConversationRefetchSeq = useRef(0)
  const [resolvedApprovals, setResolvedApprovals] = useState<
    Record<string, Exclude<ApprovalStatus, 'waiting_user'>>
  >({})
  const closeContext = useAgentUiStore((state) => state.closeContext)
  const openContext = useAgentUiStore((state) => state.openContext)
  const messagePages = useInfiniteQuery({
    queryKey: [...conversationKeys.messages(conversationId), 'timeline'],
    queryFn: ({ pageParam }) => fetchConversationMessages(conversationId, {
      limit: MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max,
      cursor: pageParam,
    }),
    initialPageParam: null as number | null,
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
  const latestApproval = authoritativeWaitingSeq !== null
    ? Object.values(stream.approvalEvents)
        .filter((event) => event.seq === authoritativeWaitingSeq)
        .map(approvalCardFromWaitingEvent)
        .find((approval) => approval !== null) ?? null
    : null
  const approvalRestoring = authoritativeWaitingSeq !== null && latestApproval === null
  const approval = latestApproval
    ? { ...latestApproval, status: resolvedApprovals[latestApproval.approvalId] ?? latestApproval.status }
    : null
  const persistedToolCallIds = new Set(
    messages.flatMap((message) => message.role === 'tool' && message.tool_call_id ? [message.tool_call_id] : []),
  )
  const toolCards = Object.entries(stream.toolEvents)
    .filter(([id]) => !persistedToolCallIds.has(id))
    .map(([id, event]) => genericToolCardFromEvent(id, event))
  const activeTurn = archived
    ? false
    : freshLifecycle
      ? freshLifecycle.phase === 'waiting' || freshLifecycle.phase === 'active'
      : conversation.data?.status === 'responding' || conversation.data?.status === 'waiting_user'
  const turnFailed = !archived && (freshLifecycle
    ? freshLifecycle.phase === 'failed'
    : conversation.data?.status === 'failed')

  if (conversation.isLoading) {
    return <main className="flex min-h-[60svh] items-center justify-center" role="status"><LoaderCircle aria-hidden="true" className="mr-2 size-4 animate-spin" />正在恢复会话…</main>
  }
  if (conversation.isError || !conversation.data) {
    return (
      <main className="mx-auto max-w-xl p-6">
        <div role="alert" className="mo-blueprint-panel space-y-4 border-red-200 p-5">
          <h1 className="font-semibold">会话暂时无法加载</h1>
          <p className="text-sm text-[var(--mo-ink-muted)]">没有展示服务端技术详情。你可以安全重试。</p>
          <Button type="button" variant="outline" aria-label="重试加载会话" onClick={() => void conversation.refetch()}><RefreshCw aria-hidden="true" />重试</Button>
        </div>
      </main>
    )
  }

  const rawTitle = conversation.data.title?.trim() ?? ''
  const title = rawTitle
    ? safeBusinessText(rawTitle, '会话标题无法安全显示')
    : '未命名会话'

  return (
    <main className="flex h-[calc(100svh-4rem)] min-w-0 flex-col overflow-hidden">
      <header className="mo-subtle-field flex min-w-0 flex-wrap items-center justify-between gap-3 border-b border-[var(--mo-line)] px-4 py-3 sm:px-6">
        <div className="min-w-0">
          <p className="text-[0.65rem] font-semibold tracking-[0.18em] text-[var(--mo-blue)] uppercase">Agent conversation</p>
          <h1 className="truncate text-lg font-semibold">{title}</h1>
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-2 text-xs text-[var(--mo-ink-muted)]">
          {stream.connection === 'reconnecting' ? <span role="status" className="inline-flex items-center gap-1.5"><RefreshCw aria-hidden="true" className="size-3.5 animate-spin" />正在重新连接…</span> : null}
          {stream.connection === 'connecting' ? <span role="status">正在连接实时状态…</span> : null}
          {conversation.data.status === 'idle' && messages.length > 0 ? <span className="inline-flex items-center gap-1"><ShieldCheck aria-hidden="true" className="size-3.5" />已恢复服务端记录</span> : null}
          {archived ? <span className="inline-flex items-center gap-1 text-slate-700"><Archive aria-hidden="true" className="size-3.5" />此会话已归档</span> : null}
        </div>
      </header>

      <section className="min-h-0 min-w-0 flex-1 overflow-x-hidden overflow-y-auto" aria-label="会话内容">
        {turnFailed ? (
          <div className="px-3 pt-4 sm:px-6"><AgentErrorCard error={{ code: 'AGENT_TURN_FAILED', message: '本轮研究未能完成。', resolution: '请检查会话状态后重试。', retryable: true }} /></div>
        ) : null}
        {approvalRestoring ? (
          <p role="status" aria-label="正在恢复审批信息…" className="px-3 pt-4 text-sm text-[var(--mo-ink-muted)] sm:px-6">正在恢复审批信息…</p>
        ) : null}
        {approval ? <div className="space-y-3 px-3 pt-4 sm:px-6"><ApprovalCard approval={approval} onResolved={(approvalId, status) => setResolvedApprovals((current) => ({ ...current, [approvalId]: status }))} /></div> : null}
        {toolCards.length > 0 ? <div className="space-y-3 px-3 pt-4 sm:px-6">{toolCards.map((tool) => <ToolCallCard key={tool.id} model={tool} />)}</div> : null}
        {messagePages.isLoading ? <p role="status" className="px-6 py-10">正在加载消息…</p> : null}
        {messagePages.isError ? <div role="alert" className="px-6 py-8"><p>消息暂时无法加载。</p><Button className="mt-3" type="button" size="sm" variant="outline" onClick={() => void messagePages.refetch()}>重试加载消息</Button></div> : null}
        {!messagePages.isLoading && !messagePages.isError ? <MessageTimeline messages={messages} draftByTurn={stream.draftByTurn} /> : null}

        {messages.some((message) => message.task_id || message.evidence_ids.length > 0) ? (
          <div className="flex min-w-0 flex-wrap gap-2 px-3 pb-4 sm:px-6" aria-label="会话上下文快捷查看">
            {[...new Set(messages.flatMap((message) => message.task_id ? [message.task_id] : []))].map((taskId) => (
              <Button key={taskId} type="button" size="sm" variant="outline" onClick={() => openContext({ kind: 'task', id: taskId })}>查看任务上下文</Button>
            ))}
            {[...new Set(messages.flatMap((message) => message.evidence_ids))].map((evidenceId) => (
              <Button key={evidenceId} type="button" size="sm" variant="ghost" onClick={() => openContext({ kind: 'evidence', id: evidenceId })}>查看证据上下文</Button>
            ))}
          </div>
        ) : null}
        {messagePages.hasNextPage ? (
          <div className="flex justify-center px-4 pb-6">
            <Button type="button" variant="outline" disabled={messagePages.isFetchingNextPage} onClick={() => void messagePages.fetchNextPage()}>
              {messagePages.isFetchingNextPage ? '正在加载…' : '加载更多消息'}
            </Button>
          </div>
        ) : null}
      </section>

      <AgentComposer conversationId={conversationId} activeTurn={activeTurn} archived={archived} />
      <AgentContextDrawer evidenceTaskIds={evidenceTaskIds} />
    </main>
  )
}
