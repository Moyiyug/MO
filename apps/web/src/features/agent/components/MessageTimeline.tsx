import { TASK_STATUS_COPY } from '@/lib/uiCopy'
import { Check, ChevronDown, Compass, Copy, Pin, RotateCcw, TriangleAlert, UserRound } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import { lensOption } from '@/features/notebook/lens'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import { Button } from '@/components/ui/button'
import type { AgentMessageHandoff } from '@/stores/agentUiStore'
import type { AgentToolChoice, ConversationMessage } from '@/types/agent'

import {
  toolCardFromMessage,
  toolCardFromPresentation,
  type ToolCardModel,
} from '../presentationModels'
import { buildAgentCitationMap, ledgerEvidenceIds, markInferences } from '../agentCitations'
import { safeAgentMarkdown } from '../toolPresentation'

import { AssistantStream } from './AssistantStream'
import { ToolCallCard } from './ToolCallCard'

/** Typography only — no disclosure fold on chat bubbles. */
const ANSWER_READABLE = true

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
  /** Notebook mode: render assistant markdown (S/E citations open the source on click). */
  renderAssistantMarkdown?: (message: ConversationMessage) => ReactNode
  onSaveNote?: (message: ConversationMessage) => void
  savedMessageIds?: Set<string>
  onChooseTask?: (choice: AgentToolChoice) => void
  /** Display-time rewrite of user text (e.g. legacy task ids → task titles). */
  formatUserText?: (text: string) => string
  /** Re-ask the question that produced the latest answer. */
  onRegenerate?: (question: string) => void
  onDiscover?: (question: string) => void
  emptyState?: ReactNode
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
        className="mt-2 text-xs text-m3-primary"
      >
        {statusCopy}
      </p>
      {handoff.status === 'failed' && onRetry ? (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="mt-3 border-m3-info-line bg-white/70 text-m3-on-primary-container hover:bg-m3-primary-container hover:text-m3-on-primary-container"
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

type GroupedItem = TimelineItem | { kind: 'tools'; messages: ConversationMessage[] }

/** Collapse runs of consecutive tool messages into one compact row so tool output never floods the thread. */
function groupTools(items: TimelineItem[]): GroupedItem[] {
  const out: GroupedItem[] = []
  for (const item of items) {
    if (item.kind === 'message' && item.message.role === 'tool') {
      const last = out[out.length - 1]
      if (last && last.kind === 'tools') last.messages.push(item.message)
      else out.push({ kind: 'tools', messages: [item.message] })
      continue
    }
    out.push(item)
  }
  return out
}

function ResourceLinks({
  message,
  onEvidenceClick,
}: {
  message: ConversationMessage
  onEvidenceClick?: (evidenceId: string) => void
}) {
  const ledger = ledgerEvidenceIds(message.evidence_ids)
  if (!message.task_id && ledger.length === 0) return null
  return (
    <div className="mo-msg-resources">
      {message.task_id ? (
        <Link
          to={routePaths.tasks.detail(message.task_id)}
          className="mo-chip-link"
        >
          打开研究任务
        </Link>
      ) : null}
      {ledger.slice(0, 12).map((evidenceId, index) => (
        <button
          key={evidenceId}
          type="button"
          aria-label={`查看证据 E${String(index + 1).padStart(2, '0')}`}
          className="mo-chip-link"
          onClick={() => onEvidenceClick?.(evidenceId)}
        >
          证据 {index + 1}
        </button>
      ))}
      {ledger.length > 12 ? (
        <span className="rounded border border-dashed border-m3-outline-variant bg-m3-surface-container-low px-2 py-1 text-m3-on-surface-variant">
          另有 {ledger.length - 12} 条
        </span>
      ) : null}
    </div>
  )
}

const CITATION = /\[(?:E\d{1,3}|S\d{1,3}(?:\.\d{1,3})?)\]/

function TaskChoices({ choices, onChoose }: { choices: AgentToolChoice[]; onChoose?: (choice: AgentToolChoice) => void }) {
  const [picked, setPicked] = useState<string | null>(null)
  return (
    <div className="mo-choice-card" aria-label="选择研究任务">
      <p className="mo-choice-head">找到 {choices.length} 个可能的研究任务，选一个继续：</p>
      <ul>
        {choices.map((choice) => (
          <li key={choice.task_id}>
            <button
              type="button"
              disabled={Boolean(picked) || !onChoose}
              aria-pressed={picked === choice.task_id}
              onClick={() => {
                setPicked(choice.task_id)
                onChoose?.(choice)
              }}
            >
              <b>{choice.title}</b>
              <small>
                {TASK_STATUS_COPY[choice.status]?.label ?? '状态未知'}
                {choice.has_report ? ' · 有报告' : ''}
                {choice.updated_at ? ` · 更新于 ${new Date(choice.updated_at).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })}` : ''}
              </small>
              {choice.detail ? <small className="mo-choice-detail">{choice.detail}</small> : null}
              {picked === choice.task_id ? <Check className="size-4 text-[var(--mo-cobalt)]" aria-hidden="true" /> : null}
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}

function toolModel(message: ConversationMessage, toolCardsById: Record<string, ToolCardModel>): ToolCardModel {
  const model = message.tool_call_id ? toolCardsById[message.tool_call_id] : undefined
  const persistedModel = message.tool_presentation
    ? toolCardFromPresentation(message.tool_presentation)
    : toolCardFromMessage(message)
  return model ?? persistedModel!
}

function ToolGroup({
  messages,
  toolCardsById,
  onChooseTask,
}: {
  messages: ConversationMessage[]
  toolCardsById: Record<string, ToolCardModel>
  onChooseTask?: (choice: AgentToolChoice) => void
}) {
  const models = messages.map((message) => toolModel(message, toolCardsById))
  // A lookup made while creating a new task (duplicate check) is not a request to pick one.
  const creatingTask = models.some((model) => model.toolName === 'task_manage.create_task')
  const choices = creatingTask ? [] : models.flatMap((model) => model.choices ?? [])
  const attention = models.some((model) => model.status === 'failed' || model.status === 'waiting_user')
  const running = models.find((model) => model.status === 'running' || model.status === 'proposed')
  return (
    <div className="mo-tool-group">
      {models.length === 1 ? (
        <ToolCallCard model={models[0]} />
      ) : (
        <details open={attention}>
          <summary className={`mo-tool-group-summary ${running ? 'is-active' : attention ? 'is-attention' : 'is-done'}`}>
            <span className="mo-tool-dot" aria-hidden="true">{running || attention ? <i /> : <Check />}</span>
            <span className="truncate">{running ? `正在调用 ${running.label}` : `已调用 ${models.length} 项能力`}</span>
            <ChevronDown aria-hidden="true" className="mo-tool-row-chevron" />
          </summary>
          <div className="mo-tool-group-body">
            {models.map((model) => <ToolCallCard key={model.id} model={model} />)}
          </div>
        </details>
      )}
      {choices.length > 1 ? <TaskChoices choices={choices} onChoose={onChooseTask} /> : null}
    </div>
  )
}

function AssistantActions({
  message,
  onSaveNote,
  saved,
  uncited,
  onRegenerate,
  onDiscover,
}: {
  message: ConversationMessage
  onSaveNote?: (message: ConversationMessage) => void
  saved: boolean
  uncited: boolean
  onRegenerate?: () => void
  onDiscover?: () => void
}) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="mo-msg-actions">
      {onSaveNote ? (
        <button type="button" className="ui-btn ui-btn--secondary ui-btn--sm" disabled={saved} onClick={() => onSaveNote(message)} aria-label="存为笔记">
          {saved ? <Check aria-hidden="true" /> : <Pin aria-hidden="true" />}
          {saved ? '已存为笔记' : '存为笔记'}
        </button>
      ) : null}
      <button
        type="button"
        className="ui-btn ui-btn--ghost ui-btn--icon"
        aria-label={copied ? '已复制' : '复制回答'}
        data-tip={copied ? '已复制' : '复制'}
        onClick={() => {
          void navigator.clipboard?.writeText(message.content).then(() => {
            setCopied(true)
            globalThis.setTimeout(() => setCopied(false), 1500)
          })
        }}
      >
        {copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}
      </button>
      {onRegenerate ? (
        <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label="重新回答" data-tip="重新回答" onClick={onRegenerate}>
          <RotateCcw aria-hidden="true" />
        </button>
      ) : null}
      {onDiscover ? (
        <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" onClick={onDiscover} aria-label="打开发现来源">
          <Compass aria-hidden="true" />打开发现来源
        </button>
      ) : null}
      {uncited ? (
        <span className="mo-uncited" data-tip="这条回答没有附来源引用，请核对后再使用">
          <TriangleAlert aria-hidden="true" />未附引用
        </span>
      ) : null}
    </div>
  )
}

function MessageCard({
  message,
  toolCardsById,
  onEvidenceClick,
  renderAssistantMarkdown,
  onSaveNote,
  saved,
  formatUserText,
  onRegenerate,
  onDiscover,
}: {
  message: ConversationMessage
  toolCardsById: Record<string, ToolCardModel>
  onEvidenceClick?: (evidenceId: string) => void
  renderAssistantMarkdown?: (message: ConversationMessage) => ReactNode
  onSaveNote?: (message: ConversationMessage) => void
  saved: boolean
  formatUserText?: (text: string) => string
  onRegenerate?: () => void
  onDiscover?: () => void
}) {
  if (message.role === 'tool') {
    return <ToolCallCard model={toolModel(message, toolCardsById)} />
  }

  if (message.role === 'system') {
    return (
      <section className="rounded-[var(--m3-r-lg)] bg-m3-surface-container-low px-4 py-3 text-sm text-m3-on-surface-variant">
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
        {message.preference_snapshot ? <p className="mo-lens-used">本次使用：{lensOption(message.preference_snapshot.lens).label}</p> : null}
        <p className="whitespace-pre-wrap break-words">{formatUserText ? formatUserText(message.content) : message.content}</p>
      </div>
    )
  }

  const uncited = message.content.length > 160 && !CITATION.test(message.content) && !message.content.includes('推断') && !asksUser(message.content)
  let body: ReactNode
  if (renderAssistantMarkdown) {
    body = renderAssistantMarkdown(message)
  } else {
    const citations = buildAgentCitationMap(message.content, message.evidence_ids)
    const markdown = markInferences(
      safeAgentMarkdown(citations.markdown, '回答包含无法安全展示的技术信息。'),
    )
    body = (
      <SafeMarkdown
        markdown={markdown}
        className="mo-msg-prose"
        readable={ANSWER_READABLE}
        citationTitles={citations.titles}
        onCitationClick={(href) => {
          const evidenceId = citations.evidenceByHref[href]
          if (evidenceId) onEvidenceClick?.(evidenceId)
        }}
      />
    )
  }
  return (
    <div className="mo-agent-message-assistant">
      {body}
      <ResourceLinks message={message} onEvidenceClick={onEvidenceClick} />
      <AssistantActions message={message} onSaveNote={onSaveNote} saved={saved} uncited={uncited} onRegenerate={onRegenerate} onDiscover={onDiscover} />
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
  renderAssistantMarkdown,
  onSaveNote,
  savedMessageIds,
  onChooseTask,
  formatUserText,
  emptyState,
  onRegenerate,
  onDiscover,
}: MessageTimelineProps) {
  const items = buildTimeline(messages, draftByTurn)
  const ordered = [...messages].sort((left, right) => left.seq - right.seq)
  const lastAssistant = [...ordered].reverse().find((message) => message.role === 'assistant')
  const lastQuestion = lastAssistant
    ? [...ordered].reverse().find((message) => message.role === 'user' && message.seq < lastAssistant.seq)
    : undefined

  if (items.length === 0 && !handoff) {
    if (emptyState) return <>{emptyState}</>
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
      {groupTools(items).map((item) =>
        item.kind === 'tools' ? (
          <li key={`tools:${item.messages[0].id}`} className="min-w-0">
            <ToolGroup messages={item.messages} toolCardsById={toolCardsById} onChooseTask={onChooseTask} />
          </li>
        ) : (
          <li
            key={item.kind === 'message' ? `message:${item.message.id}` : `draft:${item.turnId}`}
            className="min-w-0"
          >
            {item.kind === 'message' ? (
              <MessageCard
                message={item.message}
                toolCardsById={toolCardsById}
                onEvidenceClick={onEvidenceClick}
                renderAssistantMarkdown={renderAssistantMarkdown}
                onSaveNote={onSaveNote}
                saved={savedMessageIds?.has(item.message.id) ?? false}
                formatUserText={formatUserText}
                onRegenerate={
                  onRegenerate && lastQuestion && item.message.id === lastAssistant?.id
                    ? () => onRegenerate(lastQuestion.content)
                    : undefined
                }
                onDiscover={
                  onDiscover && lastQuestion && item.message.id === lastAssistant?.id
                    ? () => onDiscover(lastQuestion.content)
                    : undefined
                }
              />
            ) : (
              <AssistantStream content={item.content} />
            )}
          </li>
        ),
      )}
    </ol>
  )
}

/** A clarifying turn (it ends by asking the user to choose) states no facts, so no citation is expected. */
function asksUser(content: string): boolean {
  const last = content.trim().split(/\n\s*\n/).pop() ?? ''
  return /[？?]\s*$/.test(last) || /^(请告诉我|请选择|请确认|你想|您想)/.test(last.trim())
}
