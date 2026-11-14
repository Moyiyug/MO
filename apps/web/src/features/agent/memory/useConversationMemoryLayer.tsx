import { useEffect, useMemo, useState, type ReactNode } from 'react'

import { useCompactConversation, useConversationMemoryEvents, useMemoryChipAction } from '@/api/conversationMemory'
import { notebookWriteUnconfirmed } from '@/features/notebook/notebookWrites'
import type { ConversationMessage } from '@/types/agent'

import { CompactionDivider, MemoryChipRow, type MemoryAction, type MemoryActionFeedback } from './MemoryChips'
import { isCompactCommand, placeMemoryEvents } from './memoryPlacement'

export type CompactStatus =
  | { kind: 'idle' }
  | { kind: 'running' }
  | { kind: 'done' }
  | { kind: 'info'; text: string }

const REASON_TEXT: Record<string, string> = {
  nothing_to_compact: '对话还很短，暂时没有可以压缩的内容。',
  turn_running: '正在回复中，等这一轮结束后再压缩。',
  disabled: '当前没有开启会话压缩。',
  unchanged: '没有新的内容需要压缩。',
}

export function useConversationMemoryLayer(conversationId: string, messages: ConversationMessage[], busy: boolean) {
  const events = useConversationMemoryEvents(conversationId)
  const compactMutation = useCompactConversation(conversationId)
  const chipAction = useMemoryChipAction(conversationId)
  const [feedback, setFeedback] = useState<Record<string, MemoryActionFeedback>>({})
  const [reading, setReading] = useState<string | null>(null)
  const [status, setStatus] = useState<CompactStatus>({ kind: 'idle' })
  useEffect(() => {
    if (status.kind !== 'done' && status.kind !== 'info') return
    const timer = setTimeout(() => setStatus({ kind: 'idle' }), 10_000)
    return () => clearTimeout(timer)
  }, [status])
  const placement = useMemo(() => placeMemoryEvents(messages, events.data), [messages, events.data])
  const clearFeedback = (id: string) => setFeedback((previous) => {
    const next = { ...previous }
    delete next[id]
    return next
  })
  const updateMemory = (id: string, action: MemoryAction) => {
    const current = feedback[id]
    if (chipAction.isPending || reading || (current && current.state !== 'submit-error')) return
    setFeedback((previous) => ({ ...previous, [id]: { state: 'pending', action } }))
    chipAction.mutate({ id, action }, {
      onSuccess: () => clearFeedback(id),
      onError: (error) => setFeedback((previous) => ({
        ...previous, [id]: { state: notebookWriteUnconfirmed(error) ? 'unknown' : 'submit-error', action },
      })),
    })
  }
  const rereadMemory = async (id: string) => {
    const attempt = feedback[id]
    if (!attempt || reading) return
    setReading(id)
    const read = await events.refetch()
    const current = read.data?.memories.find((item) => item.id === id)
    if (read.isError) {
      setFeedback((all) => ({ ...all, [id]: { ...attempt, state: 'read-error' } }))
    } else if (current && (
      (attempt.action === 'confirm' && ['active', 'superseded'].includes(current.status)) ||
      (attempt.action === 'reject' && current.status === 'rejected') ||
      (attempt.action === 'revert' && current.status === 'deleted') ||
      (attempt.action === 'restore' && current.status === 'active')
    )) {
      clearFeedback(id)
    } else {
      setFeedback((all) => ({ ...all, [id]: { ...attempt, state: attempt.state === 'continued' ? 'continued' : 'unmatched' } }))
    }
    setReading(null)
  }

  const compact = () => {
    if (compactMutation.isPending) return
    if (busy) {
      setStatus({ kind: 'info', text: REASON_TEXT.turn_running })
      return
    }
    setStatus({ kind: 'running' })
    compactMutation.mutate(undefined, {
      onSuccess: (result) => setStatus(result.ok ? { kind: 'done' } : { kind: 'info', text: REASON_TEXT[result.reason] ?? '这次没有压缩。' }),
      onError: () => setStatus({ kind: 'info', text: '压缩没有完成，对话内容没有变化，可以稍后再试。' }),
    })
  }

  const handleSlash = (text: string): boolean => {
    if (!isCompactCommand(text)) return false
    compact()
    return true
  }

  const beforeMessage = (message: ConversationMessage): ReactNode => {
    const record = placement.dividers[message.id]
    return record ? <CompactionDivider record={record} /> : null
  }
  const afterMessage = (message: ConversationMessage): ReactNode => {
    const items = placement.chips[message.id]?.filter(item => item.status === 'proposed' || feedback[item.id])
    return items?.length ? (
      <MemoryChipRow
        items={items}
        busy={chipAction.isPending || reading !== null}
        feedback={feedback}
        onAction={updateMemory}
        onRead={(id) => void rereadMemory(id)}
        onContinue={(id) => setFeedback((all) => all[id]?.state === 'unmatched'
          ? { ...all, [id]: { ...all[id], state: 'continued' } } : all)}
      />
    ) : null
  }
  return { compact, handleSlash, beforeMessage, afterMessage, status, placement }
}
