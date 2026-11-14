import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ProposalView } from '@/types/proposal'
import type { ResearchDraft, ResearchExperiment, ResearchExperimentsView, ResearchField, StudyRun, StudySpec } from '@/types/researchWorkspace'
import { MOError, api } from './client'
import { proposalKeys } from './proposals'

const basePath = (cid: string) => `/api/proposals/${encodeURIComponent(cid)}`
export const studyKeys = { list: (cid: string) => ['research-experiments', cid] as const }

export function useResearchGuide(cid: string, topic: string | null) {
  return useQuery({
    queryKey: ['research-guide', cid, topic], enabled: Boolean(topic), retry: false,
    queryFn: ({ signal }) => api<{
      title: string; definition: string; example: string; source: string
      prediction?: { question: string; choices: string[]; answer: number; feedback: string }
    }>(
      `${basePath(cid)}/research/guide/${encodeURIComponent(topic ?? '')}`, { signal },
    ),
  })
}

export function useResearchDraftEdit(cid: string) {
  const cache = useQueryClient()
  return useMutation({
    mutationFn: (input: { base_version: number; values?: Partial<Record<ResearchField, string>>; pins?: Partial<Record<ResearchField, boolean>>; change_id?: string }) =>
      api<ProposalView & { result?: ResearchDraft }>(`${basePath(cid)}/research${input.change_id ? '/undo' : ''}`, {
        method: input.change_id ? 'POST' : 'PATCH', body: JSON.stringify(input),
      }),
    onSuccess: async (response) => {
      await cache.cancelQueries({ queryKey: proposalKeys.detail(cid), exact: true })
      cache.setQueryData<ProposalView>(proposalKeys.detail(cid), previous =>
        (previous?.research?.version ?? -1) > (response.research?.version ?? 0) ? previous : response)
      void cache.invalidateQueries({ queryKey: studyKeys.list(cid) })
      void cache.invalidateQueries({ queryKey: proposalKeys.list() })
    },
  })
}

export function useResearchExperiments(cid: string, enabled: boolean) {
  return useQuery({
    queryKey: studyKeys.list(cid), enabled, retry: false,
    queryFn: ({ signal }) => api<ResearchExperimentsView>(`${basePath(cid)}/experiments`, { signal }),
    refetchInterval: (query) => query.state.data?.experiments.some(experiment => experiment.versions.some(version =>
      version.runs.some(run => run.status === 'running' || run.status === 'preparing'))) ? 1250 : false,
  })
}

type StudyAction =
  | { type: 'create'; request_id: string; example: StudySpec['domain'] }
  | { type: 'create'; request_id: string; spec: StudySpec }
  | { type: 'revise'; id: string; revision: number; spec: StudySpec }
  | { type: 'prepare'; id: string; revision: number }
  | { type: 'approve' | 'start' | 'recover' | 'cancel'; id: string; revision: number; run: StudyRun }

export function createResearchExperiment(cid: string, action: Extract<StudyAction, { type: 'create' }>) {
  const body = 'example' in action ? { request_id: action.request_id, example: action.example } : { request_id: action.request_id, spec: action.spec }
  return api<ResearchExperiment>(`${basePath(cid)}/experiments`, { method: 'POST', body: JSON.stringify(body) })
}

export function useStudyAction(cid: string) {
  const cache = useQueryClient()
  return useMutation({
    retry: false,
    mutationFn: (action: StudyAction) => {
      const root = `${basePath(cid)}/experiments`
      if (action.type === 'create') return createResearchExperiment(cid, action)
      const path = `${root}/${encodeURIComponent(action.id)}`
      if (action.type === 'revise') return api<ResearchExperiment>(path, {
        method: 'PATCH', body: JSON.stringify({ base_revision: action.revision, spec: action.spec }),
      })
      const body = action.type === 'prepare' ? { revision: action.revision } : {
        revision: action.revision, run_id: action.run.id, plan_version: action.run.plan_version, plan_hash: action.run.plan_hash,
      }
      return api<ResearchExperiment>(`${path}/${action.type}`, { method: 'POST', body: JSON.stringify(body) }, undefined, 60_000)
    },
    onSuccess: async (experiment) => {
      await cache.cancelQueries({ queryKey: studyKeys.list(cid) })
      cache.setQueryData<ResearchExperimentsView>(studyKeys.list(cid), view => {
        if (!view) return view
        const rows = view.experiments.filter(row => row.id !== experiment.id)
        return { ...view, experiments: [...rows, experiment].sort((a, b) => a.created_at.localeCompare(b.created_at)) }
      })
    },
    onSettled: () => { void cache.invalidateQueries({ queryKey: studyKeys.list(cid) }) },
  })
}

export function studyError(error: unknown, fallback: string) {
  return error instanceof MOError && error.status >= 400 && error.status < 500 ? error.message : fallback
}
