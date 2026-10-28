import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api, MOError } from './client'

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

export function useKernelSandbox() {
  return useQuery({ queryKey: kernelKeys.sandbox(), queryFn: fetchKernelSandbox, staleTime: 60_000 })
}

export function useKernelApprovals(enabled = true) {
  return useQuery({
    queryKey: kernelKeys.approvals(),
    queryFn: fetchKernelApprovals,
    enabled,
    refetchInterval: (query) => (query.state.data === undefined && query.state.error ? false : 2_000),
    retry: false,
  })
}

export function useAnswerKernelApproval() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ id, outcome }: { id: string; outcome: KernelApprovalOutcome }) =>
      answerKernelApproval(id, outcome),
    onSettled: () => client.invalidateQueries({ queryKey: kernelKeys.approvals() }),
  })
}
