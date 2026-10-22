import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { LearningPreferences, LearningPreferencesPatch } from '@/types/learningPreferences'

import { api } from './client'

export const learningPreferenceKeys = {
  global: () => ['settings', 'learning-preferences'] as const,
}

const path = '/api/settings/learning-preferences'

export function fetchLearningPreferences(): Promise<LearningPreferences> {
  return api<LearningPreferences>(path)
}

export function patchLearningPreferences(patch: LearningPreferencesPatch): Promise<LearningPreferences> {
  return api<LearningPreferences>(path, { method: 'PATCH', body: JSON.stringify(patch) })
}

export function useLearningPreferences() {
  return useQuery({
    queryKey: learningPreferenceKeys.global(),
    queryFn: fetchLearningPreferences,
  })
}

export function usePatchLearningPreferences() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: patchLearningPreferences,
    onSuccess: (saved) => {
      queryClient.setQueryData(learningPreferenceKeys.global(), saved)
    },
  })
}
