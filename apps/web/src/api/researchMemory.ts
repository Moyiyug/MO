import { useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'

export type ResearchLearningStatus = 'introduced' | 'self_reported' | 'applied' | 'review'

export interface ResearchMemoryItem {
  id: string
  kind: 'preference' | 'episode'
  content: string
  revision: string
  concept: string | null
  learning_status: ResearchLearningStatus | null
  source_message_id: string | null
}

export interface ResearchMemoryUse {
  id: string
  revision: string
  reason: string
  stale: boolean
  content: string | null
}

export interface ResearchLearningConcept {
  concept: string
  learning_status: ResearchLearningStatus
  source_message_id: string | null
}

export interface ResearchMemoryView {
  enabled: boolean
  items: ResearchMemoryItem[]
  used: ResearchMemoryUse[]
  concepts: ResearchLearningConcept[]
}

const endpoint = (id: string) => `/api/memory/research/${encodeURIComponent(id)}`
export const researchMemoryKey = (id: string) => ['memory', 'research', id] as const

export function useResearchMemory(id: string, revision?: string | null) {
  const client = useQueryClient()
  useEffect(() => {
    if (revision) void client.invalidateQueries({ queryKey: researchMemoryKey(id) })
  }, [client, id, revision])
  return useQuery({
    queryKey: researchMemoryKey(id),
    queryFn: ({ signal }) => api<ResearchMemoryView>(endpoint(id), { signal }),
    staleTime: 15_000,
  })
}

type MemoryAction =
  | { type: 'create'; content: string }
  | { type: 'edit'; id: string; content: string; revision: string }
  | { type: 'forget'; id: string; revision: string }

export function useChangeResearchMemory(id: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn(action: MemoryAction): Promise<ResearchMemoryItem | { ok: boolean }> {
      if (action.type === 'create') {
        return api<ResearchMemoryItem>(endpoint(id), {
          method: 'POST', body: JSON.stringify({ content: action.content }),
        })
      }
      const path = `${endpoint(id)}/${encodeURIComponent(action.id)}`
      if (action.type === 'forget') {
        return api<{ ok: boolean }>(`${path}?revision=${encodeURIComponent(action.revision)}`, { method: 'DELETE' })
      }
      return api<ResearchMemoryItem>(path, {
        method: 'PATCH', body: JSON.stringify({ content: action.content, revision: action.revision }),
      })
    },
    onSuccess: () => client.invalidateQueries({ queryKey: researchMemoryKey(id) }),
  })
}
