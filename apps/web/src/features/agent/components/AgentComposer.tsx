import { LoaderCircle, SendHorizontal } from 'lucide-react'
import { useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { useNavigate } from 'react-router-dom'

import {
  useCreateConversation,
  useSubmitConversationMessage,
} from '@/api/conversations'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { routePaths } from '@/app/routePaths'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import { useAgentUiStore } from '@/stores/agentUiStore'

export interface AgentComposerProps {
  conversationId?: string
  activeTurn?: boolean
  archived?: boolean
  placeholder?: string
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
  const selectedSkillId = useAgentUiStore((state) => state.selectedSkillId)
  const boundTaskId = useAgentUiStore((state) => state.boundTaskId)
  const submittingRef = useRef(false)
  const pendingSubmissionRef = useRef<PendingSubmission | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [submitFailed, setSubmitFailed] = useState(false)
  const unavailable = activeTurn || archived
  const disabled = unavailable || isSubmitting

  const submit = async () => {
    const rawDraftSnapshot = draft
    const content = rawDraftSnapshot.trim()
    if (!content || disabled || submittingRef.current) return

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
    if (
      event.key !== 'Enter' ||
      event.shiftKey ||
      event.nativeEvent.isComposing
    ) {
      return
    }
    event.preventDefault()
    void submit()
  }

  return (
    <form
      className="min-w-0 border-t border-[var(--mo-line)] bg-[var(--mo-paper-glass)] p-3 sm:p-4"
      onSubmit={handleSubmit}
      aria-label="Agent 消息输入"
    >
      <div className="mo-blueprint-panel flex min-w-0 items-end gap-2 p-2 sm:gap-3 sm:p-3">
        <Textarea
          aria-label="发送给 Agent"
          value={draft}
          onChange={(event) => setDraft(draftKey, event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={placeholder}
          disabled={disabled}
          rows={2}
          className="max-h-48 min-h-16 min-w-0 resize-y border-0 bg-transparent shadow-none focus-visible:ring-0"
        />
        <Button
          type="submit"
          size="icon"
          aria-label="发送消息"
          disabled={disabled || !draft.trim()}
          className="shrink-0"
        >
          {isSubmitting ? (
            <LoaderCircle aria-hidden="true" className="animate-spin" />
          ) : (
            <SendHorizontal aria-hidden="true" />
          )}
        </Button>
      </div>
      <div className="mt-2 flex min-w-0 flex-wrap items-center justify-between gap-2 px-1 text-xs text-[var(--mo-ink-muted)]">
        {isSubmitting ? (
          <span
            role="status"
            aria-label={conversationId ? '正在发送消息' : '正在创建会话'}
          >
            {conversationId ? '正在发送消息…' : '正在创建会话…'}
          </span>
        ) : null}
        <span>Enter 发送 · Shift + Enter 换行</span>
        {activeTurn ? <span role="status">Agent 正在回复，请稍候。</span> : null}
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
