import { useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ProposalContractPatch, ProposalDepth, ProposalMode, ProposalStage, ProposalSummary, ProposalView, LandscapeLabel } from '@/types/proposal'

import { MOError, api } from './client'
import { conversationKeys } from './conversations'

export const proposalKeys = {
  all: ['proposals'] as const,
  list: () => ['proposals', 'list'] as const,
  detail: (cid: string) => ['proposals', cid] as const,
  source: (projectId: string) => ['proposals', 'source', projectId] as const,
  action: (cid: string) => ['proposal-action', cid] as const,
}

const post = (body: unknown) => ({ method: 'POST', body: JSON.stringify(body) })
async function readProposal(cid: string, signal?: AbortSignal) {
  const view = await api<ProposalView>(`/api/proposals/${encodeURIComponent(cid)}`, { signal })
  if (view?.conversation_id !== cid || !view.contract || !Array.isArray(view.task_proposals)) {
    throw new MOError(200, 'unexpected_status', 'Missing current proposal data')
  }
  return view
}

export function useProposals() {
  return useQuery({ queryKey: proposalKeys.list(), queryFn: () => api<ProposalSummary[]>('/api/proposals') })
}

export function useProposalSource(projectId: string) {
  return useQuery({
    queryKey: proposalKeys.source(projectId),
    queryFn: ({ signal }) => api<{ conversation_id: string }>(`/api/proposals/by-project/${encodeURIComponent(projectId)}`, { signal }),
    retry: false,
  })
}

export function useProposal(cid: string | undefined, enabled = true, poll = false) {
  return useQuery({
    queryKey: proposalKeys.detail(cid ?? ''),
    queryFn: ({ signal }) => readProposal(cid!, signal),
    enabled: Boolean(cid) && enabled,
    refetchInterval: poll ? 2500 : false,
    retry: false,
  })
}

export function useReadCurrentProposal(cid: string) {
  const qc = useQueryClient()
  return async () => {
    const queryKey = proposalKeys.detail(cid)
    await qc.cancelQueries({ queryKey, exact: true })
    return qc.fetchQuery({ queryKey, queryFn: ({ signal }) => readProposal(cid, signal), staleTime: 0, retry: false })
  }
}

export function useCreateProposal() {
  const qc = useQueryClient()
  return useMutation({
    retry: false,
    mutationFn: (body: { seed: string; depth: ProposalDepth; mode?: ProposalMode; title?: string }) => api<ProposalView>('/api/proposals', post(body), 201),
    onSuccess: () => qc.invalidateQueries({ queryKey: proposalKeys.all }),
  })
}

export function useDeleteProposal() {
  const qc = useQueryClient()
  return useMutation({
    retry: false,
    mutationFn: (cid: string) => api<void>(`/api/proposals/${encodeURIComponent(cid)}`, { method: 'DELETE' }, 204),
    onSuccess: async (_data, cid) => {
      const queryKey = proposalKeys.list()
      await qc.cancelQueries({ queryKey, exact: true })
      qc.setQueryData<ProposalSummary[]>(queryKey, (rows) => rows?.filter((row) => row.conversation_id !== cid))
      void qc.invalidateQueries({ queryKey, exact: true })
      void qc.invalidateQueries({ queryKey: conversationKeys.lists })
      void qc.invalidateQueries({ queryKey: conversationKeys.detail(cid), exact: true })
    },
  })
}

export type ProposalAction =
  | { type: 'answers'; answers: { id: string; answer: string }[] }
  | { type: 'label'; itemId: string; label: LandscapeLabel | null }
  | { type: 'advance'; force?: boolean }
  | { type: 'back'; stage: ProposalStage }
  | { type: 'depth'; depth: ProposalDepth }
  | { type: 'checkpoint'; nodeId: string; choice: number | null }
  | { type: 'choose'; directionId: string }
  | { type: 'resolve'; critiqueId: string; resolution: 'accepted' | 'rebutted' | 'assumption' }
  | { type: 'contract'; fields: ProposalContractPatch }
  | { type: 'derive'; proposalIds: string[] }
  | { type: 'guidedOffer'; decision: 'accept' | 'decline' }

function request(cid: string, a: ProposalAction): Promise<ProposalView> {
  const base = `/api/proposals/${encodeURIComponent(cid)}`
  switch (a.type) {
    case 'answers': return api(`${base}/answers`, post({ answers: a.answers }))
    case 'label': return api(`${base}/landscape/${encodeURIComponent(a.itemId)}/label`, post({ label: a.label }))
    case 'advance': return api(`${base}/advance`, post({ force: Boolean(a.force) }))
    case 'back': return api(`${base}/back`, post({ stage: a.stage }))
    case 'depth': return api(`${base}/depth`, post({ depth: a.depth }))
    case 'checkpoint': return api(`${base}/checkpoint`, post({ node_id: a.nodeId, choice: a.choice }))
    case 'choose': return api(`${base}/directions/${encodeURIComponent(a.directionId)}/choose`, post({}))
    case 'resolve': return api(`${base}/critiques/${encodeURIComponent(a.critiqueId)}/resolve`, post({ resolution: a.resolution }))
    case 'contract': return api(base + '/contract', { method: 'PATCH', body: JSON.stringify(a.fields) })
    case 'derive': return api(`${base}/derive`, post({ proposal_ids: a.proposalIds }), undefined, 60_000)
    case 'guidedOffer': return api(`${base}/guided-offer`, post({ decision: a.decision }))
  }
}

export function useProposalAction(cid: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: proposalKeys.action(cid),
    retry: false,
    mutationFn: (a: ProposalAction) => request(cid, a),
    onSuccess: async (view) => {
      if (view?.conversation_id !== cid) return
      await qc.cancelQueries({ queryKey: proposalKeys.detail(cid), exact: true })
      qc.setQueryData(proposalKeys.detail(cid), view)
      void qc.invalidateQueries({ queryKey: proposalKeys.list() })
    },
  })
}

export function useProposalActionPending(cid: string) {
  return useIsMutating({ mutationKey: proposalKeys.action(cid), exact: true }) > 0
}
