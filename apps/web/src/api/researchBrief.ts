import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ResearchBrief, ResearchBriefPatch } from '@/types/researchBrief'

import { api } from './client'

const briefKey = (cid: string) => ['research-brief', cid] as const
const briefPath = (cid: string) => `/api/proposals/${encodeURIComponent(cid)}/brief`

export function useResearchBrief(cid: string, enabled: boolean) {
  return useQuery({
    queryKey: briefKey(cid),
    queryFn: ({ signal }) => api<ResearchBrief>(briefPath(cid), { signal }),
    enabled,
    retry: false,
  })
}

export function useResearchBriefWrite(cid: string) {
  const cache = useQueryClient()
  const queryKey = briefKey(cid)
  return useMutation({
    scope: { id: `research-brief:${cid}` },
    mutationFn: (patch: ResearchBriefPatch | null) => patch
      ? api<ResearchBrief>(briefPath(cid), { method: 'PATCH', body: JSON.stringify(patch) })
      : api<ResearchBrief>(`${briefPath(cid)}/refresh`, { method: 'POST' }),
    onSuccess: async (brief) => {
      await cache.cancelQueries({ queryKey, exact: true })
      cache.setQueryData<ResearchBrief>(queryKey, (current) =>
        current && current.version > brief.version ? current : brief)
    },
    retry: false,
  })
}
