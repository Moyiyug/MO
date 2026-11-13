import { create } from 'zustand'
import type { RegenerateArtifactRequest, RegenerationPlanCreate } from '@/types'

export type RegenerationStage = 'preview' | 'approve' | 'execute'
export interface RegenerationIssue {
  state: 'unknown' | 'conflict' | 'submit-error'
  stage: RegenerationStage
  description: string
}
export interface RegenerationDraft {
  instance: number
  taskId: string
  targetKind: 'artifact' | 'section'
  targetKey: string
  baseVersion: number
  reportVersion?: number
  feedback: string
  category?: RegenerateArtifactRequest['feedback_category']
  request: { preview: RegenerationPlanCreate; execution: RegenerateArtifactRequest } | null
  pending: RegenerationStage | 'rebase' | null
  issue: RegenerationIssue | null
  // References only: returned server plans/results live in TanStack Query.
  planId: string | null
  resultKey: string | null
}

let nextInstance = 0
export const regenerationDraftKey = (taskId: string, kind: 'artifact' | 'section', target: string) => `${taskId}:${kind}:${target}`
export const regenerationCacheKeys = {
  all: (taskId: string) => ['regeneration-ui', taskId] as const,
  plan: (taskId: string, id: string) => ['regeneration-ui', taskId, 'plan', id] as const,
  result: (taskId: string, key: string) => ['regeneration-ui', taskId, 'result', key] as const,
}

export const useRegenerationUiStore = create<{
  drafts: Record<string, RegenerationDraft>
  ensure: (input: Pick<RegenerationDraft, 'taskId' | 'targetKind' | 'targetKey' | 'baseVersion' | 'reportVersion'>) => void
  update: (key: string, instance: number, patch: Partial<RegenerationDraft>) => void
  remove: (key: string, instance: number) => void
}>((set) => ({
  drafts: {},
  ensure: (input) => set((state) => {
    const key = regenerationDraftKey(input.taskId, input.targetKind, input.targetKey)
    if (state.drafts[key]) return state
    return { drafts: { ...state.drafts, [key]: { ...input, instance: ++nextInstance, feedback: '', request: null, pending: null, issue: null, planId: null, resultKey: null } } }
  }),
  update: (key, instance, patch) => set((state) => state.drafts[key]?.instance === instance
    ? { drafts: { ...state.drafts, [key]: { ...state.drafts[key], ...patch } } }
    : state),
  remove: (key, instance) => set((state) => {
    if (state.drafts[key]?.instance !== instance) return state
    const drafts = { ...state.drafts }
    delete drafts[key]
    return { drafts }
  }),
}))
