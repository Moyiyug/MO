import { useEffect, useMemo, useState, type ReactNode } from 'react'

import { useCompactConversation, useConversationMemoryEvents, useMemoryChipAction } from '@/api/conversationMemory'
import type { ConversationMessage } from '@/types/agent'

import { CompactionDivider, MemoryChipRow } from './MemoryChips'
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
  const [status, setStatus] = useState<CompactStatus>({ kind: 'idle' })
  useEffect(() => {
    if (status.kind !== 'done' && status.kind !== 'info') return
    const timer = setTimeout(() => setStatus({ kind: 'idle' }), 10_000)
    return () => clearTimeout(timer)
  }, [status])
  const placement = useMemo(() => placeMemoryEvents(messages, events.data), [messages, events.data])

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
    const items = placement.chips[message.id]
    return items?.length ? (
      <MemoryChipRow
        items={items}
        busyId={chipAction.isPending ? chipAction.variables?.id ?? null : null}
        onAction={(id, action) => chipAction.mutate({ id, action })}
      />
    ) : null
  }
  return { compact, handleSlash, beforeMessage, afterMessage, status, placement }
}

export function ConversationMemoryStatus({ state }: { state: CompactStatus }) {
  if (state.kind === 'idle') return null
  const text = state.kind === 'running' ? '正在压缩对话上下文…'
    : state.kind === 'done' ? '已压缩：较早的对话换成了摘要，点分隔线上的「查看摘要」可以展开。'
      : state.text
  return <p role="status" className="mo-thread-wrap mo-mem-status">{text}</p>
}
