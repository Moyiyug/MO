import { useQuery, type UseQueryOptions } from '@tanstack/react-query'

import type { ModelCapabilitiesResponse } from '@/types'

import { api } from './client'

export const modelKeys = {
  capabilities: () => ['models', 'capabilities'] as const,
}

export function fetchModelCapabilities(): Promise<ModelCapabilitiesResponse> {
  return api<ModelCapabilitiesResponse>('/api/models/capabilities')
}

export function useModelCapabilities(
  options?: Omit<UseQueryOptions<ModelCapabilitiesResponse>, 'queryKey' | 'queryFn'>,
) {
  return useQuery({
    ...options,
    queryKey: modelKeys.capabilities(),
    queryFn: fetchModelCapabilities,
  })
}
