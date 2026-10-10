import { useQuery } from '@tanstack/react-query'

import type { MetaDefaultsResponse } from '@/types'

import { api } from './client'

export const metaKeys = {
  defaults: () => ['meta', 'defaults'] as const,
}

export function fetchMetaDefaults(): Promise<MetaDefaultsResponse> {
  return api<MetaDefaultsResponse>('/api/meta/defaults')
}

export function useMetaDefaults() {
  return useQuery({
    queryKey: metaKeys.defaults(),
    queryFn: fetchMetaDefaults,
    staleTime: 5 * 60_000,
  })
}
