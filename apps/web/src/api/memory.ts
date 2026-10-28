import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'

export type MemoryScope = 'user' | 'notebook' | 'project'
export type MemoryKind = 'preference' | 'fact' | 'episode' | 'procedure'

export interface MemoryItem {
  id: string
  scope: MemoryScope
  scope_id: string | null
  kind: MemoryKind
  content: string
  source_ref: string | null
  status: 'active' | 'superseded' | 'deleted'
  superseded_by: string | null
  confidence: number
  created_at: string | null
  updated_at: string | null
}

export interface MemorySettingsState {
  retrieval: boolean
  auto_extract: boolean
}

export interface MemoryList {
  items: MemoryItem[]
  settings: MemorySettingsState
}

const base = '/api/memory'
export const memoryKeys = {
  all: ['memory'] as const,
  list: (scope: string, q: string) => ['memory', 'list', scope, q] as const,
}

export function useMemories(scope: MemoryScope | 'all', q: string) {
  const params = new URLSearchParams()
  if (scope !== 'all') params.set('scope', scope)
  if (q.trim()) params.set('q', q.trim())
  const qs = params.toString()
  return useQuery({
    queryKey: memoryKeys.list(scope, q.trim()),
    queryFn: () => api<MemoryList>(qs ? `${base}?${qs}` : base),
  })
}

function useInvalidate() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: memoryKeys.all })
}

export function useCreateMemory() {
  const done = useInvalidate()
  return useMutation({
    mutationFn: (body: { content: string; kind: MemoryKind; scope?: MemoryScope }) =>
      api<{ op: 'add' | 'update' | 'noop'; item: MemoryItem }>(base, { method: 'POST', body: JSON.stringify(body) }),
    onSuccess: done,
  })
}

export function useEditMemory() {
  const done = useInvalidate()
  return useMutation({
    mutationFn: ({ id, content }: { id: string; content: string }) =>
      api<MemoryItem>(`${base}/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify({ content }) }),
    onSuccess: done,
  })
}

export function useDeleteMemory() {
  const done = useInvalidate()
  return useMutation({
    mutationFn: (id: string) => api<{ ok: boolean }>(`${base}/${encodeURIComponent(id)}`, { method: 'DELETE' }),
    onSuccess: done,
  })
}

export function useRestoreMemory() {
  const done = useInvalidate()
  return useMutation({
    mutationFn: (id: string) =>
      api<MemoryItem>(`${base}/${encodeURIComponent(id)}/restore`, { method: 'POST', body: '{}' }),
    onSuccess: done,
  })
}

export function useSaveMemorySettings() {
  const done = useInvalidate()
  return useMutation({
    mutationFn: (body: Partial<MemorySettingsState>) =>
      api<MemorySettingsState>(`${base}/settings/current`, { method: 'PUT', body: JSON.stringify(body) }),
    onSuccess: done,
  })
}
