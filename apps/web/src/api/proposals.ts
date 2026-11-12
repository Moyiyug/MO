import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ProposalContractPatch, ProposalDepth, ProposalStage, ProposalSummary, ProposalView, LandscapeLabel } from '@/types/proposal'

import { api } from './client'

export const proposalKeys = {
  all: ['proposals'] as const,
  list: () => ['proposals', 'list'] as const,
  detail: (cid: string) => ['proposals', cid] as const,
}

const post = (body: unknown) => ({ method: 'POST', body: JSON.stringify(body) })

export function useProposals() {
  return useQuery({ queryKey: proposalKeys.list(), queryFn: () => api<ProposalSummary[]>('/api/proposals') })
}

export function useProposal(cid: string | undefined, enabled = true, poll = false) {
  return useQuery({
    queryKey: proposalKeys.detail(cid ?? ''),
    queryFn: () => api<ProposalView>(`/api/proposals/${encodeURIComponent(cid!)}`),
    enabled: Boolean(cid) && enabled,
    refetchInterval: poll ? 2500 : false,
    retry: false,
  })
}

export function useCreateProposal() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { seed: string; depth: ProposalDepth; title?: string }) => api<ProposalView>('/api/proposals', post(body), 201),
    onSuccess: () => qc.invalidateQueries({ queryKey: proposalKeys.all }),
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
    mutationFn: (a: ProposalAction) => request(cid, a),
    onSuccess: (view) => {
      qc.setQueryData(proposalKeys.detail(cid), view)
      void qc.invalidateQueries({ queryKey: proposalKeys.list() })
    },
  })
}
