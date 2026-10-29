import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'
import type { MemoryItem } from './memory'

export interface CompactionRecord {
  cut_message_id: string
  summary: string
  manual: boolean
  at: number | null
  pressure_before?: number | null
  pressure_after?: number | null
}

export interface ConversationMemoryItem extends Omit<MemoryItem, 'status'> {
  status: 'active' | 'superseded' | 'deleted' | 'proposed' | 'rejected'
  op: 'add' | 'update' | 'propose'
  replaced_id: string | null
  replaced_content: string | null
}

export interface ConversationMemoryEvents {
  compactions: CompactionRecord[]
  memories: ConversationMemoryItem[]
}

export type CompactResult =
  | { ok: true; compaction: CompactionRecord }
  | { ok: false; reason: 'nothing_to_compact' | 'turn_running' | 'disabled' | 'unchanged' }

export const conversationMemoryKeys = {
  events: (conversationId: string) => ['conversation-memory', conversationId] as const,
}

/** Polled while the chat is open: extraction lands a few seconds after a turn ends. */
export function useConversationMemoryEvents(conversationId: string, pollMs = 4000) {
  return useQuery({
    queryKey: conversationMemoryKeys.events(conversationId),
    queryFn: () => api<ConversationMemoryEvents>(
      `/api/conversations/${encodeURIComponent(conversationId)}/memory-events`,
    ),
    refetchInterval: pollMs,
    refetchIntervalInBackground: false,
  })
}

function useRefresh(conversationId: string) {
  const qc = useQueryClient()
  return () => Promise.all([
    qc.invalidateQueries({ queryKey: conversationMemoryKeys.events(conversationId) }),
    qc.invalidateQueries({ queryKey: ['memory'] }),
  ])
}

/** Summaries call the model synchronously; allow a slow reply. */
export const COMPACT_TIMEOUT_MS = 180_000

export function useCompactConversation(conversationId: string) {
  const refresh = useRefresh(conversationId)
  return useMutation({
    mutationFn: () => api<CompactResult>(
      `/api/conversations/${encodeURIComponent(conversationId)}/compact`,
      { method: 'POST', body: '{}' }, undefined, COMPACT_TIMEOUT_MS,
    ),
    onSuccess: () => refresh(),
  })
}

export function useMemoryChipAction(conversationId: string) {
  const refresh = useRefresh(conversationId)
  return useMutation({
    mutationFn: ({ id, action }: { id: string; action: 'confirm' | 'reject' | 'revert' | 'restore' }) =>
      api<unknown>(`/api/memory/${encodeURIComponent(id)}/${action}`, { method: 'POST', body: '{}' }),
    onSuccess: () => refresh(),
  })
}
