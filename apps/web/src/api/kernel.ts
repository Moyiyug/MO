import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, getApiBaseUrl, MOError } from './client'

export interface KernelSandboxStatus {
  os: string
  backend: string
  available: boolean
  enforcement: 'full' | 'partial' | 'none' | string
  shell: string
  landlock_abi?: number | null
  notes: string[]
  effective_default_mode: string
  network?: { mode: string; enforcement: string; whitelist: string[] }
}

export interface KernelApproval {
  id: string
  session_id: string
  tool: string
  call_id: string | null
  kind: 'tool' | 'escalation' | 'network' | string
  reason: string
  detail: Record<string, unknown>
  asked_at: number
}

export type KernelApprovalOutcome = 'allowed-once' | 'rejected'

export const kernelKeys = {
  sandbox: () => ['kernel', 'sandbox'] as const,
  approvals: () => ['kernel', 'approvals'] as const,
  runs: () => ['kernel', 'runs'] as const,
  subagents: (sessionId: string) => ['kernel', 'subagents', sessionId] as const,
}

/** 404 means MO_AGENT_KERNEL is off: the kernel routes are not registered. */
function kernelOff(error: unknown): boolean {
  return error instanceof MOError && error.status === 404
}

export async function fetchKernelSandbox(): Promise<KernelSandboxStatus | null> {
  try {
    return await api<KernelSandboxStatus>('/kernel/sandbox')
  } catch (error) {
    if (kernelOff(error)) return null
    throw error
  }
}

export async function fetchKernelApprovals(): Promise<KernelApproval[]> {
  try {
    return (await api<{ items: KernelApproval[] }>('/kernel/approvals')).items
  } catch (error) {
    if (kernelOff(error)) return []
    throw error
  }
}

export function answerKernelApproval(id: string, outcome: KernelApprovalOutcome) {
  return api<{ ok: boolean }>(`/kernel/approvals/${encodeURIComponent(id)}`, {
    method: 'POST',
    body: JSON.stringify({ outcome }),
  })
}

/** True when the API mounts /kernel/* (MO_AGENT_KERNEL on); read once from /health. */
export function useKernelEnabled() {
  return useQuery({
    queryKey: [...kernelKeys.sandbox(), 'enabled'],
    queryFn: async () => (await api<{ kernel?: string }>('/health')).kernel === 'on',
    staleTime: Infinity,
    retry: false,
  })
}

export function useKernelSandbox() {
  const enabled = useKernelEnabled()
  return useQuery({
    queryKey: kernelKeys.sandbox(),
    // Kernel off: skip the request (it would 404) and report "not mounted" as null.
    queryFn: () => (enabled.data === false ? Promise.resolve(null) : fetchKernelSandbox()),
    enabled: enabled.isFetched,
    staleTime: 60_000,
  })
}

/** Pending approvals pushed over SSE; falls back to 2 s polling when the stream is unavailable. */
export function useKernelApprovals(enabled = true, ownsUpdates = true) {
  const client = useQueryClient()
  const [streaming, setStreaming] = useState(false)
  useEffect(() => {
    if (!enabled || !ownsUpdates || typeof EventSource === 'undefined') return
    const source = new EventSource(`${getApiBaseUrl()}/kernel/approvals/stream`)
    source.addEventListener('approvals', (event) => {
      try {
        const items = (JSON.parse((event as MessageEvent).data) as { items: KernelApproval[] }).items
        client.setQueryData(kernelKeys.approvals(), items)
        setStreaming(true)
      } catch {
        /* malformed frame: keep the last list */
      }
    })
    source.onerror = () => {
      setStreaming(false)
      if (source.readyState === EventSource.CLOSED) source.close()
    }
    return () => source.close()
  }, [client, enabled, ownsUpdates])
  return useQuery({
    queryKey: kernelKeys.approvals(),
    queryFn: fetchKernelApprovals,
    enabled,
    refetchInterval: (query) =>
      !ownsUpdates || streaming || (query.state.data === undefined && query.state.error) ? false : 2_000,
    retry: false,
  })
}

export interface KernelRun {
  session_id: string
  workspace: string
  prompt: string
  status: 'running' | 'done' | 'cancelled' | 'error' | string
  text: string | null
  stop: string | null
  steps: number
  started: number
  prompt_tokens: number
  cache_hit_tokens: number
  completion_tokens: number
  cost_usd: number
}

export interface KernelRunsState {
  workspace_root_configured: boolean
  workspaces: string[]
  items: KernelRun[]
}

export interface KernelSubagentEvent {
  kind: 'start' | 'progress' | 'end' | string
  child_id: string
  label?: string
  mode?: string
  step?: number
  stop?: string
  steps?: number
  cost_usd?: number
  prompt?: number | string
  completion?: number
  tools?: string[]
  tool?: string
  brief?: string
  summary?: string
}

export function useKernelRuns() {
  return useQuery({
    queryKey: kernelKeys.runs(),
    queryFn: async () => {
      try {
        return await api<KernelRunsState>('/kernel/runs')
      } catch (error) {
        if (kernelOff(error)) return null
        throw error
      }
    },
    refetchInterval: (query) =>
      query.state.data?.items.some((r) => r.status === 'running') ? 1_500 : false,
    retry: false,
  })
}

export function useStartKernelRun() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: { workspace: string; prompt: string }) =>
      api<KernelRun>('/kernel/runs', { method: 'POST', body: JSON.stringify(body) }),
    onSettled: () => client.invalidateQueries({ queryKey: kernelKeys.runs() }),
  })
}

export function useCancelKernelRun() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (sessionId: string) =>
      api<{ ok: boolean }>(`/kernel/runs/${encodeURIComponent(sessionId)}/cancel`, { method: 'POST' }),
    onSettled: () => client.invalidateQueries({ queryKey: kernelKeys.runs() }),
  })
}

export function useKernelSubagents(sessionId: string | null, live: boolean) {
  return useQuery({
    queryKey: kernelKeys.subagents(sessionId ?? ''),
    queryFn: async () =>
      (await api<{ items: KernelSubagentEvent[] }>(
        `/kernel/sessions/${encodeURIComponent(sessionId ?? '')}/subagents`,
      )).items,
    enabled: Boolean(sessionId),
    refetchInterval: live ? 1_500 : false,
  })
}

export function useAnswerKernelApproval() {
  const client = useQueryClient()
  return useMutation({
    retry: false,
    mutationFn: ({ id, outcome }: { id: string; outcome: KernelApprovalOutcome }) =>
      answerKernelApproval(id, outcome),
    onSettled: () => client.invalidateQueries({ queryKey: kernelKeys.approvals() }),
  })
}
