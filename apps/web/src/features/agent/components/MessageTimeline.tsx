import { TASK_STATUS_COPY } from '@/lib/uiCopy'
import { Brain, Check, ChevronDown, Compass, Copy, Pin, RotateCcw, TriangleAlert, UserRound } from 'lucide-react'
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
import { agentCitations, ledgerEvidenceIds } from '../agentCitations'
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
  renderAssistantDraft?: (content: string) => ReactNode
  onSaveNote?: (message: ConversationMessage) => void
  savedMessageIds?: Set<string>
  onChooseTask?: (choice: AgentToolChoice) => void
  /** Display-time rewrite of user text (e.g. legacy task ids → task titles). */
  formatUserText?: (text: string) => string
  showPreferenceSnapshot?: boolean
  /** Re-ask the question that produced the latest answer. */
  onRegenerate?: (question: string) => void
  onDiscover?: (question: string) => void
  emptyState?: ReactNode
  /** Live reasoning per turn from the stream (model.status kind=reasoning). */
  reasoningByTurn?: Record<string, string[]>
  /** Tool cards still streaming (not yet persisted), shown inside the active turn's process block. */
  liveToolCards?: ToolCardModel[]
  /** Turn currently running; its process block stays open until the answer starts. */
  activeTurnId?: string | null
  /** Rendered right before a stored message (e.g. the compaction divider). */
  beforeMessage?: (message: ConversationMessage) => ReactNode
  /** Rendered right after a stored message (e.g. the "已记住 · 撤销" chips). */
  afterMessage?: (message: ConversationMessage) => ReactNode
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

interface ProcessItem {
  kind: 'process'
  turnId: string
  steps: GroupedItem[]
  reasoning: string[]
  live: boolean
}

type FoldedItem = GroupedItem | ProcessItem

function itemTurn(item: GroupedItem): string | null {
  if (item.kind === 'draft') return item.turnId
  if (item.kind === 'tools') return item.messages[0].turn_id
  return item.message.turn_id
}

/**
 * Fold each turn's thinking and tool-calling into one process block, so only the final answer
 * stays visible. The final answer is the turn's last assistant message after its last tool call
 * (or its streaming draft); earlier interim assistant notes are part of the process.
 */
function foldProcess(
  grouped: GroupedItem[],
  reasoningByTurn: Record<string, string[]>,
  liveToolCards: ToolCardModel[],
  activeTurnId: string | null | undefined,
): FoldedItem[] {
  const finalIndex = new Map<string, number>()
  const lastToolIndex = new Map<string, number>()
  grouped.forEach((item, index) => {
    const turn = itemTurn(item)
    if (!turn) return
    if (item.kind === 'tools') lastToolIndex.set(turn, index)
    if (item.kind === 'draft' || (item.kind === 'message' && item.message.role === 'assistant')) finalIndex.set(turn, index)
  })
  for (const [turn, index] of [...finalIndex]) {
    if ((lastToolIndex.get(turn) ?? -1) > index) finalIndex.delete(turn)
  }
  const reasoningFor = (turn: string) => {
    const final = finalIndex.has(turn) ? grouped[finalIndex.get(turn)!] : undefined
    const persisted = final?.kind === 'message' ? final.message.meta?.reasoning ?? [] : []
    return persisted.length > 0 ? persisted : reasoningByTurn[turn] ?? []
  }
  const out: FoldedItem[] = []
  const blocks = new Map<string, ProcessItem>()
  const block = (turn: string) => {
    let current = blocks.get(turn)
    if (!current) {
      const live = turn === activeTurnId && !finalIndex.has(turn)
      current = { kind: 'process', turnId: turn, steps: [], reasoning: reasoningFor(turn), live }
      blocks.set(turn, current)
      out.push(current)
    }
    return current
  }
  grouped.forEach((item, index) => {
    const turn = itemTurn(item)
    const isUser = item.kind === 'message' && item.message.role === 'user'
    if (!turn || isUser) {
      out.push(item)
      return
    }
    if (finalIndex.get(turn) === index) {
      if (reasoningFor(turn).length > 0) block(turn)
      out.push(item)
      return
    }
    if (item.kind === 'tools' || (item.kind === 'message' && item.message.role === 'assistant')) {
      block(turn).steps.push(item)
      return
    }
    out.push(item)
  })
  if (activeTurnId && !finalIndex.has(activeTurnId)) {
    const live = liveToolCards.length > 0 || (reasoningByTurn[activeTurnId]?.length ?? 0) > 0
    if (live || blocks.has(activeTurnId)) {
      const current = block(activeTurnId)
      // Keep the live block last so it sits right above the composer while the turn runs.
      out.splice(out.indexOf(current), 1)
      out.push(current)
    }
  }
  return out
}

function processSummary(item: ProcessItem, models: ToolCardModel[]): string {
  const running = models.find((model) => model.status === 'running' || model.status === 'proposed')
  if (item.live) return running ? `正在调用 ${running.label}` : item.reasoning.length > 0 && models.length === 0 ? '正在思考' : '正在处理'
  const parts: string[] = []
  if (item.reasoning.length > 0) parts.push('已思考')
  if (models.length > 0) parts.push(`调用 ${models.length} 项能力`)
  return parts.length > 0 ? parts.join(' · ') : '处理过程'
}

function ProcessBlock({
  item,
  toolCardsById,
  liveToolCards,
  onChooseTask,
  renderStep,
}: {
  item: ProcessItem
  toolCardsById: Record<string, ToolCardModel>
  liveToolCards: ToolCardModel[]
  onChooseTask?: (choice: AgentToolChoice) => void
  renderStep: (step: GroupedItem) => ReactNode
}) {
  const [toggled, setToggled] = useState<boolean | null>(null)
  const persisted = item.steps.flatMap((step) => step.kind === 'tools' ? step.messages.map((message) => toolModel(message, toolCardsById)) : [])
  const live = item.live ? liveToolCards : []
  const models = [...persisted, ...live]
  const reproIds = [...new Set(models.flatMap((model) => model.reproRunId ? [model.reproRunId] : []))]
  const attention = models.some((model) => model.status === 'failed' || model.status === 'waiting_user')
  const creatingTask = models.some((model) => model.toolName === 'task_manage.create_task')
  const choices = creatingTask ? [] : models.flatMap((model) => model.choices ?? [])
  // Live while the turn runs; folds itself as soon as the answer starts. A manual toggle wins.
  const open = toggled ?? (item.live || attention)
  const bodyId = `process-${item.turnId}`
  return (
    <div className={`mo-process ${item.live ? 'is-live' : ''}`}>
      <button
        type="button"
        className="mo-process-summary"
        aria-expanded={open}
        aria-controls={bodyId}
        onClick={() => setToggled(!open)}
      >
        <span className="mo-process-icon" aria-hidden="true">{item.live ? <i /> : <Brain />}</span>
        <span className="mo-process-label">{processSummary(item, models)}</span>
        <ChevronDown aria-hidden="true" className="mo-process-chevron" />
      </button>
      {open ? (
        <div id={bodyId} className="mo-process-body">
          {item.reasoning.map((text, index) => (
            <div key={`r${index}`} className="mo-process-reasoning">
              <p className="mo-process-step-label">思考{item.reasoning.length > 1 ? ` ${index + 1}` : ''}</p>
              <p className="whitespace-pre-wrap break-words">{text}</p>
            </div>
          ))}
          {item.steps.map((step) => (
            <div key={step.kind === 'tools' ? `t:${step.messages[0].id}` : step.kind === 'message' ? `m:${step.message.id}` : `d:${step.turnId}`} className="mo-process-step">
              {renderStep(step)}
            </div>
          ))}
          {live.map((model) => <ToolCallCard key={model.id} model={model} />)}
        </div>
      ) : null}
      {choices.length > 1 ? <TaskChoices choices={choices} onChoose={onChooseTask} /> : null}
      {!open && reproIds.map((id) => (
        <Link key={id} to={`/repro/${encodeURIComponent(id)}`} className="mo-chip-link">
          打开复现工作台
        </Link>
      ))}
    </div>
  )
}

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
  const guideNames: Record<string, string> = {
    'bandit-window': '固定窗口', 'bandit-regret': '动态伪遗憾', 'coverage-resampling': '覆盖率与重采样',
  }
  const guides = message.meta?.research_guides?.filter(topic => Object.hasOwn(guideNames, topic)) ?? []
  if (!message.task_id && ledger.length === 0 && guides.length === 0) return null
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
          aria-label={evidenceId.startsWith('research-guide:') ? `查看方法说明 ${index + 1}` : `查看证据 E${String(index + 1).padStart(2, '0')}`}
          className="mo-chip-link"
          onClick={() => onEvidenceClick?.(evidenceId)}
        >
          {evidenceId.startsWith('research-guide:') ? '方法说明' : `证据 ${index + 1}`}
        </button>
      ))}
      {ledger.length > 12 ? (
        <span className="rounded border border-dashed border-m3-outline-variant bg-m3-surface-container-low px-2 py-1 text-m3-on-surface-variant">
          另有 {ledger.length - 12} 条
        </span>
      ) : null}
      {guides.map(topic => <button key={topic} type="button" className="mo-chip-link"
        onClick={() => onEvidenceClick?.(`research-guide:${topic}`)}>相关方法 · {guideNames[topic]}</button>)}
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
  hideChoices = false,
}: {
  messages: ConversationMessage[]
  toolCardsById: Record<string, ToolCardModel>
  onChooseTask?: (choice: AgentToolChoice) => void
  hideChoices?: boolean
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
      {!hideChoices && choices.length > 1 ? <TaskChoices choices={choices} onChoose={onChooseTask} /> : null}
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
  showPreferenceSnapshot,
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
  showPreferenceSnapshot: boolean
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
        {showPreferenceSnapshot && message.preference_snapshot ? <p className="mo-lens-used">本次使用：{lensOption(message.preference_snapshot.lens).label}</p> : null}
        <p className="whitespace-pre-wrap break-words">{formatUserText ? formatUserText(message.content) : message.content}</p>
      </div>
    )
  }

  const uncited = message.content.length > 160 && !CITATION.test(message.content) && !message.content.includes('推断') && !asksUser(message.content)
  let body: ReactNode
  if (renderAssistantMarkdown) {
    body = renderAssistantMarkdown(message)
  } else {
    const citations = agentCitations(message.evidence_ids)
    const markdown = safeAgentMarkdown(message.content, '回答包含无法安全展示的技术信息。')
    body = (
      <SafeMarkdown
        markdown={markdown}
        className="mo-msg-prose"
        readable={ANSWER_READABLE}
        decorate={citations.decorate}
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
  renderAssistantDraft,
  onSaveNote,
  savedMessageIds,
  onChooseTask,
  formatUserText,
  showPreferenceSnapshot = true,
  emptyState,
  onRegenerate,
  onDiscover,
  reasoningByTurn = {},
  liveToolCards = [],
  activeTurnId,
  beforeMessage,
  afterMessage,
}: MessageTimelineProps) {
  const items = buildTimeline(messages, draftByTurn)
  const ordered = [...messages].sort((left, right) => left.seq - right.seq)
  const lastAssistant = [...ordered].reverse().find((message) => message.role === 'assistant')
  const lastQuestion = lastAssistant
    ? [...ordered].reverse().find((message) => message.role === 'user' && message.seq < lastAssistant.seq)
    : undefined

  const folded = foldProcess(groupTools(items), reasoningByTurn, liveToolCards, activeTurnId)
  const strayLive = folded.some((item) => item.kind === 'process' && item.live) ? [] : liveToolCards

  if (items.length === 0 && !handoff && strayLive.length === 0) {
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
      {folded.map((item) =>
        item.kind === 'process' ? (
          <li key={`process:${item.turnId}`} className="min-w-0">
            <ProcessBlock
              item={item}
              toolCardsById={toolCardsById}
              liveToolCards={liveToolCards}
              onChooseTask={onChooseTask}
              renderStep={(step) => step.kind === 'tools'
                ? <ToolGroup messages={step.messages} toolCardsById={toolCardsById} hideChoices />
                : step.kind === 'message'
                  ? <div className="mo-process-note"><SafeMarkdown markdown={safeAgentMarkdown(step.message.content, '')} className="mo-msg-prose" /></div>
                  : null}
            />
          </li>
        ) : item.kind === 'tools' ? (
          <li key={`tools:${item.messages[0].id}`} className="min-w-0">
            <ToolGroup messages={item.messages} toolCardsById={toolCardsById} onChooseTask={onChooseTask} />
          </li>
        ) : (
          <li
            key={item.kind === 'message' ? `message:${item.message.id}` : `draft:${item.turnId}`}
            id={item.kind === 'message' ? `conversation-message-${item.message.id}` : undefined}
            tabIndex={item.kind === 'message' ? -1 : undefined}
            className="min-w-0"
          >
            {item.kind === 'message' ? beforeMessage?.(item.message) : null}
            {item.kind === 'message' ? (
              <MessageCard
                message={item.message}
                toolCardsById={toolCardsById}
                onEvidenceClick={onEvidenceClick}
                renderAssistantMarkdown={renderAssistantMarkdown}
                onSaveNote={onSaveNote}
                saved={savedMessageIds?.has(item.message.id) ?? false}
                formatUserText={formatUserText}
                showPreferenceSnapshot={showPreferenceSnapshot}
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
              <AssistantStream content={item.content} renderMarkdown={renderAssistantDraft} />
            )}
            {item.kind === 'message' ? afterMessage?.(item.message) : null}
          </li>
        ),
      )}
      {strayLive.length > 0 ? (
        <li key="live-tools" className="min-w-0 space-y-2">
          {strayLive.map((model) => <ToolCallCard key={model.id} model={model} />)}
        </li>
      ) : null}
    </ol>
  )
}

/** A clarifying turn (it ends by asking the user to choose) states no facts, so no citation is expected. */
function asksUser(content: string): boolean {
  const last = content.trim().split(/\n\s*\n/).pop() ?? ''
  return /[？?]\s*$/.test(last) || /^(请告诉我|请选择|请确认|你想|您想)/.test(last.trim())
}
