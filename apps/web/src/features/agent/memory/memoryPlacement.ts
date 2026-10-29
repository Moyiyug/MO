import type { CompactionRecord, ConversationMemoryEvents, ConversationMemoryItem } from '@/api/conversationMemory'
import type { ConversationMessage } from '@/types/agent'

export interface MemoryPlacement {
  /** user message id → compaction whose kept tail starts there (divider goes right before it). */
  dividers: Record<string, CompactionRecord>
  /** assistant message id → memories written after that reply (chips go right after it). */
  chips: Record<string, ConversationMemoryItem[]>
}

function ms(value: string | null | undefined): number {
  if (!value) return Number.NaN
  // backend rows are naive UTC (sqlite); messages carry an offset
  const iso = /[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`
  return Date.parse(iso)
}

/** Visible chip states: superseded rows were replaced by a later row of the same chat. */
export function visibleMemory(item: ConversationMemoryItem): boolean {
  return item.status !== 'superseded'
}

export function placeMemoryEvents(
  messages: ConversationMessage[],
  events: ConversationMemoryEvents | undefined,
): MemoryPlacement {
  const out: MemoryPlacement = { dividers: {}, chips: {} }
  if (!events) return out
  const ids = new Set(messages.map((m) => m.id))
  for (const record of events.compactions) {
    if (ids.has(record.cut_message_id)) out.dividers[record.cut_message_id] = record // latest wins
  }
  const replies = messages
    .filter((m) => m.role === 'assistant' && m.content.trim().length > 0)
    .sort((a, b) => a.seq - b.seq)
  if (replies.length === 0) return out
  for (const item of events.memories.filter(visibleMemory)) {
    const at = ms(item.created_at)
    let anchor = replies[replies.length - 1]
    if (!Number.isNaN(at)) {
      const before = replies.filter((m) => ms(m.created_at) <= at)
      if (before.length) anchor = before[before.length - 1]
    }
    ;(out.chips[anchor.id] ??= []).push(item)
  }
  return out
}

/** "/compact" (also "/压缩") typed alone in the composer runs a manual compaction. */
export function isCompactCommand(text: string): boolean {
  return /^\/(compact|压缩)\s*$/i.test(text.trim())
}

export const SUMMARY_SECTIONS = [
  '目标', '约束与用户偏好', '已确认的决定', '已完成', '待办', '关键事实', '遇到的错误', '用户已回答的问题', '未解决的问题',
] as const
