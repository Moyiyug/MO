import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import type { ApiKeyListResponse, ApiKeyStatus, ApiKeyTestResult } from '@/types'

import { api } from './client'
import { modelKeys } from './models'

export const apiKeyKeys = {
  list: () => ['settings', 'api-keys'] as const,
}

const base = '/api/settings/api-keys'

export function fetchApiKeys(): Promise<ApiKeyListResponse> {
  return api<ApiKeyListResponse>(base)
}

export function saveApiKey(provider: string, apiKey: string): Promise<ApiKeyStatus> {
  return api<ApiKeyStatus>(`${base}/${encodeURIComponent(provider)}`, {
    method: 'PUT',
    body: JSON.stringify({ api_key: apiKey }),
  })
}

export function clearApiKey(provider: string): Promise<ApiKeyStatus> {
  return api<ApiKeyStatus>(`${base}/${encodeURIComponent(provider)}`, { method: 'DELETE' })
}

export function testApiKey(provider: string): Promise<ApiKeyTestResult> {
  // A real provider round trip; allow longer than the default API timeout.
  return api<ApiKeyTestResult>(
    `${base}/${encodeURIComponent(provider)}/test`,
    { method: 'POST', body: '{}' },
    undefined,
    45_000,
  )
}

export function useApiKeys() {
  return useQuery({ queryKey: apiKeyKeys.list(), queryFn: fetchApiKeys })
}

function useRefreshAfterChange() {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: apiKeyKeys.list() })
    void queryClient.invalidateQueries({ queryKey: modelKeys.capabilities() })
  }
}

export function useSaveApiKey() {
  const refresh = useRefreshAfterChange()
  return useMutation({
    mutationFn: ({ provider, apiKey }: { provider: string; apiKey: string }) => saveApiKey(provider, apiKey),
    onSuccess: refresh,
  })
}

export function useClearApiKey() {
  const refresh = useRefreshAfterChange()
  return useMutation({ mutationFn: (provider: string) => clearApiKey(provider), onSuccess: refresh })
}

export function useTestApiKey() {
  return useMutation({ mutationFn: (provider: string) => testApiKey(provider) })
}
