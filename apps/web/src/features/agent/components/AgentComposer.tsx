import { ArrowUp, LoaderCircle, SendHorizontal } from 'lucide-react'
import { useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'

import {
  useCreateConversation,
  useSubmitConversationMessage,
} from '@/api/conversations'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'
import { routePaths } from '@/app/routePaths'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import { useAgentUiStore } from '@/stores/agentUiStore'

export interface AgentComposerProps {
  conversationId?: string
  activeTurn?: boolean
  archived?: boolean
  placeholder?: string
  /** Slot rendered left of the textarea (the notebook "+" menu). */
  leading?: ReactNode
  /** When false, ignore the scenario-bar skill/task pinning (notebook view lets the model route). */
  scenarioSelection?: boolean
  /** Extra hint rendered in the footer, e.g. how many sources are in context. */
  footerHint?: ReactNode
  /** A notebook settings save is in flight or its result is still unknown. */
  sendBlocked?: boolean
  /** Compact controls rendered in the tool bar next to the leading slot (e.g. thinking level). */
  toolbarExtra?: ReactNode
  /** "card": floating rounded card, textarea on top and a tool bar (+ / sources / send) below. */
  variant?: 'default' | 'card'
  /** Local slash commands (e.g. /compact): return true when handled — nothing is sent. */
  onSlashCommand?: (text: string) => boolean
}

interface PendingSubmission {
  draftKey: string
  content: string
  rawDraftSnapshot: string
  idempotencyKey: string
  targetConversationId?: string
}

export function AgentComposer({
  conversationId,
  activeTurn = false,
  archived = false,
  placeholder = '描述你想调研的问题，或让 Agent 帮你推进已有研究…',
  leading,
  scenarioSelection = true,
  footerHint,
  sendBlocked = false,
  variant = 'default',
  toolbarExtra,
  onSlashCommand,
}: AgentComposerProps) {
  const navigate = useNavigate()
  const createConversation = useCreateConversation()
  const submitMessage = useSubmitConversationMessage()
  const draftKey = conversationId ?? 'new'
  const draft = useAgentUiStore((state) => state.drafts[draftKey] ?? '')
  const setDraft = useAgentUiStore((state) => state.setDraft)
  const clearDraft = useAgentUiStore((state) => state.clearDraft)
  const beginHandoff = useAgentUiStore((state) => state.beginHandoff)
  const acceptHandoff = useAgentUiStore((state) => state.acceptHandoff)
  const failHandoff = useAgentUiStore((state) => state.failHandoff)
  const storeSkillId = useAgentUiStore((state) => state.selectedSkillId)
  const storeTaskId = useAgentUiStore((state) => state.boundTaskId)
  const selectedSkillId = scenarioSelection ? storeSkillId : null
  const boundTaskId = scenarioSelection ? storeTaskId : null
  const composing = useRef(false)
  const submittingRef = useRef(false)
  const pendingSubmissionRef = useRef<PendingSubmission | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [submitFailed, setSubmitFailed] = useState(false)
  const unavailable = activeTurn || archived
  const inputLocked = unavailable || isSubmitting
  const sendLocked = inputLocked || sendBlocked

  const submit = async () => {
    const rawDraftSnapshot = draft
    const content = rawDraftSnapshot.trim()
    if (!content || sendLocked || submittingRef.current) return
    if (content.startsWith('/') && onSlashCommand?.(content)) {
      clearDraft(draftKey)
      return
    }

    submittingRef.current = true
    setIsSubmitting(true)
    setSubmitFailed(false)
    const pendingSubmission = pendingSubmissionRef.current
    const submission =
      pendingSubmission?.draftKey === draftKey &&
      pendingSubmission.content === content
        ? { ...pendingSubmission, rawDraftSnapshot }
        : {
            draftKey,
            content,
            rawDraftSnapshot,
            idempotencyKey: createIdempotencyKey('message'),
          }
    pendingSubmissionRef.current = submission

    let targetConversationId = conversationId ?? submission.targetConversationId
    try {
      if (!targetConversationId) {
        targetConversationId = (
          await createConversation.mutateAsync({
            title: content.slice(0, 48),
          })
        ).id
      }
      const targetedSubmission = { ...submission, targetConversationId }
      pendingSubmissionRef.current = targetedSubmission

      if (!conversationId) {
        beginHandoff({
          conversationId: targetConversationId,
          content,
          idempotencyKey: targetedSubmission.idempotencyKey,
          status: 'submitting',
          preferredSkillId: selectedSkillId,
          boundTaskId,
        })
        navigate(routePaths.agent.conversation(targetConversationId), {
          replace: true,
        })
      }

      await submitMessage.mutateAsync({
        conversationId: targetConversationId,
        payload: {
          content,
          idempotency_key: targetedSubmission.idempotencyKey,
          preferred_skill_id: selectedSkillId,
          bound_task_id: boundTaskId,
        },
      })

      if (
        (useAgentUiStore.getState().drafts[draftKey] ?? '') ===
        targetedSubmission.rawDraftSnapshot
      ) {
        clearDraft(draftKey)
      }
      pendingSubmissionRef.current = null
      if (!conversationId) {
        acceptHandoff(targetConversationId)
      }
    } catch {
      if (!conversationId && targetConversationId) {
        failHandoff(targetConversationId)
      }
      setSubmitFailed(true)
    } finally {
      submittingRef.current = false
      setIsSubmitting(false)
    }
  }

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    void submit()
  }

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (!shouldSubmitOnEnter(event, composing.current)) return
    event.preventDefault()
    void submit()
  }

  const statusLine = (
    <>
      {isSubmitting ? (
        <span
          role="status"
          aria-label={conversationId ? '正在发送消息' : '正在创建会话'}
        >
          {conversationId ? '正在发送消息…' : '正在创建会话…'}
        </span>
      ) : null}
      {activeTurn ? <span role="status" className={variant === 'card' ? 'sr-only' : undefined}>Agent 正在回复，请稍候。</span> : null}
      {sendBlocked ? <span role="status">设置还在保存或结果待确认，先不开始新的一轮。</span> : null}
      {archived ? <span>此会话已归档，不能继续发送消息。</span> : null}
      {submitFailed ? (
        <span role="alert" className="text-[var(--mo-danger)]">
          消息未发送，请检查连接后重试。
        </span>
      ) : null}
    </>
  )

  if (variant === 'card') {
    return <CardComposer
      draft={draft}
      onDraft={(value) => setDraft(draftKey, value)}
      onKeyDown={handleKeyDown}
      onCompositionStart={() => { composing.current = true }}
      onCompositionEnd={() => { composing.current = false }}
      onSubmit={handleSubmit}
      responding={Boolean(activeTurn && !archived)}
      archived={Boolean(archived)}
      disabled={inputLocked}
      sendLocked={sendLocked}
      isSubmitting={isSubmitting}
      placeholder={placeholder}
      leading={leading}
      toolbarExtra={toolbarExtra}
      footerHint={footerHint}
      statusLine={statusLine}
    />
  }

  return (
    <form
      className="mo-composer min-w-0"
      onSubmit={handleSubmit}
      aria-label="Agent 消息输入"
    >
      <div className="mo-composer-box flex min-w-0 items-end gap-2 p-2 sm:gap-2.5">
        {leading}
        <Textarea
          aria-label="发送给 Agent"
          value={draft}
          onChange={(event) => setDraft(draftKey, event.target.value)}
          onKeyDown={handleKeyDown}
          onCompositionStart={() => { composing.current = true }}
          onCompositionEnd={() => { composing.current = false }}
          placeholder={placeholder}
          disabled={inputLocked}
          rows={2}
          className="max-h-48 min-h-12 min-w-0 resize-none border-0 bg-transparent text-[15px] leading-6 shadow-none focus-visible:ring-0"
        />
        <Button
          type="submit"
          size="icon"
          aria-label="发送消息"
          disabled={sendLocked || !draft.trim()}
          className="shrink-0"
        >
          {isSubmitting ? (
            <LoaderCircle aria-hidden="true" className="animate-spin" />
          ) : (
            <SendHorizontal aria-hidden="true" />
          )}
        </Button>
      </div>
      <div className="mt-1.5 flex min-w-0 flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-[var(--mo-ink-muted)]">
        {toolbarExtra}
        {footerHint ? <span className="min-w-0 truncate">{footerHint}</span> : null}
        {isSubmitting ? (
          <span
            role="status"
            aria-label={conversationId ? '正在发送消息' : '正在创建会话'}
          >
            {conversationId ? '正在发送消息…' : '正在创建会话…'}
          </span>
        ) : null}
        <span className="pointer-fine:inline hidden">Enter 发送 · Shift + Enter 换行</span>
        {activeTurn ? <span role="status">Agent 正在回复，请稍候。</span> : null}
        {sendBlocked ? <span role="status">设置还在保存或结果待确认，先不开始新的一轮。</span> : null}
      {archived ? <span>此会话已归档，不能继续发送消息。</span> : null}
        {submitFailed ? (
          <span role="alert" className="text-[var(--mo-danger)]">
            消息未发送，请检查连接后重试。
          </span>
        ) : null}
      </div>
    </form>
  )
}

interface CardComposerProps {
  draft: string
  onDraft: (value: string) => void
  onKeyDown: (event: KeyboardEvent<HTMLTextAreaElement>) => void
  onCompositionStart: () => void
  onCompositionEnd: () => void
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
  responding: boolean
  archived: boolean
  disabled: boolean
  sendLocked: boolean
  isSubmitting: boolean
  placeholder: string
  leading?: ReactNode
  toolbarExtra?: ReactNode
  footerHint?: ReactNode
  statusLine: ReactNode
}

const CARD_MAX_INPUT_PX = 192

/** Notebook composer: a single-line M3 pill that grows with the draft (up to ~8 lines). */
function CardComposer({
  draft, onDraft, onKeyDown, onCompositionStart, onCompositionEnd, onSubmit, responding, archived, disabled, sendLocked, isSubmitting, placeholder, leading, toolbarExtra, footerHint, statusLine,
}: CardComposerProps) {
  const inputRef = useRef<HTMLTextAreaElement | null>(null)
  const boxRef = useRef<HTMLDivElement | null>(null)

  useLayoutEffect(() => {
    const node = inputRef.current
    if (!node) return
    if (!draft) {
      node.style.height = ''
      node.style.overflowY = 'hidden'
      boxRef.current?.removeAttribute('data-multiline')
      return
    }
    node.style.height = 'auto'
    const next = Math.min(node.scrollHeight, CARD_MAX_INPUT_PX)
    node.style.height = `${next}px`
    node.style.overflowY = node.scrollHeight > CARD_MAX_INPUT_PX ? 'auto' : 'hidden'
    // Measured from the DOM, so write the flag straight to the DOM instead of re-rendering.
    if (next > 44) boxRef.current?.setAttribute('data-multiline', 'true')
    else boxRef.current?.removeAttribute('data-multiline')
  }, [draft])

  return (
    <form className={`mo-composer mo-composer--card min-w-0 ${responding ? 'is-responding' : ''}`} onSubmit={onSubmit} aria-label="Agent 消息输入">
      <div ref={boxRef} className="mo-composer-box m3-pill-composer">
        <Textarea
          ref={inputRef}
          aria-label="发送给 Agent"
          value={draft}
          onChange={(event) => onDraft(event.target.value)}
          onKeyDown={onKeyDown}
          onCompositionStart={onCompositionStart}
          onCompositionEnd={onCompositionEnd}
          placeholder={responding ? '回复中…' : archived ? '此笔记本已归档' : placeholder}
          disabled={disabled}
          rows={1}
          className="mo-composer-input min-w-0 resize-none border-0 bg-transparent shadow-none focus-visible:ring-0"
        />
        <div className="mo-composer-bar">
          {leading}
          {toolbarExtra}
          {footerHint ? <span className="ui-chip">{footerHint}</span> : null}
          {responding ? (
            <span className="mo-composer-send is-busy" role="status" aria-label="正在回复">
              <span className="mo-composer-busy-ring" aria-hidden="true" />
            </span>
          ) : (
            <button
              type="submit"
              aria-label="发送消息"
              disabled={sendLocked || !draft.trim()}
              className="ui-btn ui-btn--primary ui-btn--icon-md mo-composer-send"
            >
              {isSubmitting ? <LoaderCircle aria-hidden="true" className="animate-spin" /> : <ArrowUp aria-hidden="true" />}
            </button>
          )}
        </div>
      </div>
      <div className="mo-composer-status">{statusLine}</div>
    </form>
  )
}
