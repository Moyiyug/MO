import { Bot, UserRound } from 'lucide-react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import type { ConversationMessage } from '@/types/agent'

import {
  toolCardFromMessage,
  toolCardFromPresentation,
  type ToolCardModel,
} from '../presentationModels'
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

function ResourceLinks({ message }: { message: ConversationMessage }) {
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
      {message.task_id
        ? message.evidence_ids.map((evidenceId) => (
            <Link
              key={evidenceId}
              to={`${routePaths.tasks.section(message.task_id!, 'evidence')}#evidence-${encodeURIComponent(evidenceId)}`}
              aria-label={`查看证据 ${evidenceId}`}
              className="rounded border border-slate-200 bg-white px-2 py-1 text-slate-700"
            >
              查看证据
            </Link>
          ))
        : null}
    </div>
  )
}

function MessageCard({
  message,
  toolCardsById,
}: {
  message: ConversationMessage
  toolCardsById: Record<string, ToolCardModel>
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
      <div className="ml-auto min-w-0 max-w-[92%] rounded-l-xl rounded-br-xl bg-slate-900 px-4 py-3 text-sm text-white sm:max-w-[78%]">
        <div className="mb-1.5 flex items-center gap-1.5 text-xs text-slate-300">
          <UserRound aria-hidden="true" className="size-3.5" />
          你
        </div>
        <p className="whitespace-pre-wrap break-words">{message.content}</p>
      </div>
    )
  }

  return (
    <div className="min-w-0 max-w-full rounded-r-xl rounded-bl-xl border border-[var(--mo-line)] bg-white/80 px-4 py-3 shadow-sm sm:max-w-[88%]">
      <div className="mb-2 flex items-center gap-1.5 text-xs font-medium text-blue-800">
        <Bot aria-hidden="true" className="size-3.5" />
        MO Agent
      </div>
      <SafeMarkdown
        markdown={safeAgentMarkdown(
          message.content,
          '回答包含无法安全展示的技术信息。',
        )}
        className="text-sm"
      />
      <ResourceLinks message={message} />
    </div>
  )
}

export function MessageTimeline({
  messages,
  draftByTurn = {},
  toolCardsById = {},
}: MessageTimelineProps) {
  const items = buildTimeline(messages, draftByTurn)

  if (items.length === 0) {
    return (
      <div className="px-4 py-12 text-center text-sm text-[var(--mo-ink-muted)]">
        从一个研究问题开始，Agent 会在需要调用能力或审批时明确说明。
      </div>
    )
  }

  return (
    <ol aria-label="Agent 消息记录" className="min-w-0 space-y-4 px-3 py-5 sm:px-6">
      {items.map((item) => (
        <li
          key={item.kind === 'message' ? `message:${item.message.id}` : `draft:${item.turnId}`}
          className="min-w-0"
        >
          {item.kind === 'message' ? (
            <MessageCard message={item.message} toolCardsById={toolCardsById} />
          ) : (
            <AssistantStream content={item.content} />
          )}
        </li>
      ))}
    </ol>
  )
}
