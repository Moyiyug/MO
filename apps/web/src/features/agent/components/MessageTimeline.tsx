import { Bot, RotateCcw, UserRound } from 'lucide-react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { Button } from '@/components/ui/button'
import type { AgentMessageHandoff } from '@/stores/agentUiStore'
import type { ConversationMessage } from '@/types/agent'

import {
  toolCardFromMessage,
  toolCardFromPresentation,
  type ToolCardModel,
} from '../presentationModels'
import { buildAgentCitationMap, markInferences } from '../agentCitations'
import { safeAgentMarkdown } from '../toolPresentation'

import { AssistantStream } from './AssistantStream'
import { ToolCallCard } from './ToolCallCard'

type TimelineItem =
  | { kind: 'message'; message: ConversationMessage }
  | { kind: 'draft'; turnId: string; content: string }

export interface MessageTimelineProps {
  messages: ConversationMessage[]
  draftByTurn?: Record<string, string>
  toolCardsById?: Record<string, ToolCardModel>
  handoff?: AgentMessageHandoff
  onRetryHandoff?: () => void
  handoffRetrying?: boolean
  onEvidenceClick?: (evidenceId: string) => void
}

function HandoffMessage({
  handoff,
  onRetry,
  retrying,
}: {
  handoff: AgentMessageHandoff
  onRetry?: () => void
  retrying?: boolean
}) {
  const statusCopy = handoff.status === 'submitting'
    ? '正在提交研究请求'
    : handoff.status === 'accepted'
      ? '请求已接收，正在启动 Agent'
      : '研究请求未能提交'

  return (
    <div className="mo-agent-message-user mo-agent-message-handoff">
      <div className="mo-agent-message-user-meta">
        <UserRound aria-hidden="true" className="size-3.5" />
        你
      </div>
      <p className="whitespace-pre-wrap break-words">{handoff.content}</p>
      <p
        role={handoff.status === 'failed' ? 'alert' : 'status'}
        aria-label={statusCopy}
        className="mt-2 text-xs text-blue-700"
      >
        {statusCopy}
      </p>
      {handoff.status === 'failed' && onRetry ? (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="mt-3 border-blue-200 bg-white/70 text-blue-800 hover:bg-blue-100 hover:text-blue-950"
          disabled={retrying}
          onClick={onRetry}
          aria-label="重新提交研究请求"
        >
          <RotateCcw aria-hidden="true" />
          {retrying ? '正在重新提交…' : '重新提交'}
        </Button>
      ) : null}
    </div>
  )
}

function buildTimeline(
  messages: ConversationMessage[],
  draftByTurn: Record<string, string>,
): TimelineItem[] {
  const sorted = [...messages].sort(
    (left, right) => left.seq - right.seq || left.id.localeCompare(right.id),
  )
  const persistedAssistantTurns = new Set(
    sorted
      .filter((message) => message.role === 'assistant' && message.turn_id)
      .map((message) => message.turn_id as string),
  )
  const drafts = Object.entries(draftByTurn)
    .filter(
      ([turnId, content]) => content.length > 0 && !persistedAssistantTurns.has(turnId),
    )
    .map(([turnId, content]) => {
      let afterIndex = -1
      sorted.forEach((message, index) => {
        if (message.turn_id === turnId) afterIndex = index
      })
      return { kind: 'draft' as const, turnId, content, afterIndex }
    })
    .sort(
      (left, right) =>
        left.afterIndex - right.afterIndex || left.turnId.localeCompare(right.turnId),
    )

  const items: TimelineItem[] = []
  for (const draft of drafts.filter((candidate) => candidate.afterIndex < 0)) {
    if (sorted.length === 0) items.push(draft)
  }
  sorted.forEach((message, index) => {
    items.push({ kind: 'message', message })
    items.push(
      ...drafts.filter((draft) => draft.afterIndex === index),
    )
  })
  if (sorted.length > 0) {
    items.push(...drafts.filter((draft) => draft.afterIndex < 0))
  }
  return items
}

function ResourceLinks({
  message,
  onEvidenceClick,
}: {
  message: ConversationMessage
  onEvidenceClick?: (evidenceId: string) => void
}) {
  if (!message.task_id && message.evidence_ids.length === 0) return null
  return (
    <div className="mt-3 flex min-w-0 flex-wrap gap-2 text-xs">
      {message.task_id ? (
        <Link
          to={routePaths.tasks.detail(message.task_id)}
          className="rounded border border-blue-200 bg-blue-50/60 px-2 py-1 text-blue-800"
        >
          打开研究任务
        </Link>
      ) : null}
      {message.evidence_ids.slice(0, 12).map((evidenceId, index) => (
        <button
          key={evidenceId}
          type="button"
          aria-label={`查看证据 E${String(index + 1).padStart(2, '0')}`}
          className="rounded border border-slate-200 bg-white px-2 py-1 text-slate-700"
          onClick={() => onEvidenceClick?.(evidenceId)}
        >
          [{index + 1}] 证据
        </button>
      ))}
      {message.evidence_ids.length > 12 ? (
        <span className="rounded border border-dashed border-slate-300 bg-slate-50 px-2 py-1 text-slate-600">
          另有 {message.evidence_ids.length - 12} 条
        </span>
      ) : null}
    </div>
  )
}

function MessageCard({
  message,
  toolCardsById,
  onEvidenceClick,
}: {
  message: ConversationMessage
  toolCardsById: Record<string, ToolCardModel>
  onEvidenceClick?: (evidenceId: string) => void
}) {
  if (message.role === 'tool') {
    const model = message.tool_call_id
      ? toolCardsById[message.tool_call_id]
      : undefined
    const persistedModel = message.tool_presentation
      ? toolCardFromPresentation(message.tool_presentation)
      : toolCardFromMessage(message)
    return <ToolCallCard model={model ?? persistedModel!} />
  }

  if (message.role === 'system') {
    return (
      <section className="border-l-2 border-slate-300 bg-slate-50/80 px-4 py-3 text-sm text-slate-700">
        系统状态已更新。
      </section>
    )
  }

  if (message.role === 'user') {
    return (
      <div className="mo-agent-message-user">
        <div className="mo-agent-message-user-meta">
          <UserRound aria-hidden="true" className="size-3.5" />
          你
        </div>
        <p className="whitespace-pre-wrap break-words">{message.content}</p>
      </div>
    )
  }

  const citations = buildAgentCitationMap(message.content, message.evidence_ids)
  const markdown = markInferences(
    safeAgentMarkdown(citations.markdown, '回答包含无法安全展示的技术信息。'),
  )
  return (
    <div className="mo-agent-message-assistant">
      <div className="mo-agent-message-assistant-meta">
        <Bot aria-hidden="true" className="size-3.5" />
        MO Agent
      </div>
      <SafeMarkdown
        markdown={markdown}
        className="text-sm"
        citationTitles={citations.titles}
        onCitationClick={(href) => {
          const evidenceId = citations.evidenceByHref[href]
          if (evidenceId) onEvidenceClick?.(evidenceId)
        }}
      />
      <ResourceLinks message={message} onEvidenceClick={onEvidenceClick} />
    </div>
  )
}

export function MessageTimeline({
  messages,
  draftByTurn = {},
  toolCardsById = {},
  handoff,
  onRetryHandoff,
  handoffRetrying = false,
  onEvidenceClick,
}: MessageTimelineProps) {
  const items = buildTimeline(messages, draftByTurn)

  if (items.length === 0 && !handoff) {
    return (
      <div className="px-4 py-12 text-center text-sm text-[var(--mo-ink-muted)]">
        从一个研究问题开始，Agent 会在需要调用能力或审批时明确说明。
      </div>
    )
  }

  return (
    <ol aria-label="Agent 消息记录" className="mo-agent-thread">
      {handoff ? (
        <li key={`handoff:${handoff.idempotencyKey}`} className="min-w-0">
          <HandoffMessage
            handoff={handoff}
            onRetry={onRetryHandoff}
            retrying={handoffRetrying}
          />
        </li>
      ) : null}
      {items.map((item) => (
        <li
          key={item.kind === 'message' ? `message:${item.message.id}` : `draft:${item.turnId}`}
          className="min-w-0"
        >
          {item.kind === 'message' ? (
            <MessageCard message={item.message} toolCardsById={toolCardsById} onEvidenceClick={onEvidenceClick} />
          ) : (
            <AssistantStream content={item.content} />
          )}
        </li>
      ))}
    </ol>
  )
}
