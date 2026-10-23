import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { api } from './client'

export type NetworkMode = 'auto' | 'direct' | 'system' | 'custom'

export interface NetworkSettings {
  mode: NetworkMode
  proxy_url: string
  trust_fake_ip: boolean | null
  updated_at: string | null
  saved: boolean
  effective_proxy: string | null
  env_proxy: string | null
  effective_trust_fake_ip: boolean
  env_trust_fake_ip: boolean
  fake_ip_ranges: string
  learned_fake_ip_ranges: string
}

export interface NetworkSettingsInput {
  mode: NetworkMode
  proxy_url: string
  trust_fake_ip: boolean | null
  fake_ip_ranges?: string
}

export type TargetStatus = 'ok' | 'timeout' | 'proxy_unreachable' | 'rate_limited' | 'unreachable' | 'http_error'

export interface NetworkTarget {
  id: string
  label: string
  purpose: string
  status: TargetStatus
  latency_ms: number | null
  detail: string
  fake_ip: boolean
  guard_blocked?: boolean
}

export interface NetworkRecommendation {
  mode: NetworkMode
  proxy_url: string
  trust_fake_ip: boolean | null
  reason: string
}

export interface NetworkReport {
  checked_at: string
  proxy_in_use: string
  fake_ip_detected: boolean
  env_proxy: string | null
  os_proxy?: string | null
  learned_fake_ip_ranges?: string
  clash_controllers?: Array<{ port: number; auth_required: boolean; mode?: string; tun?: boolean; ports?: Record<string, number>; fake_ip_ranges?: string[] }>
  dns: Array<{ host: string; addresses: string[]; fake_ip: boolean; ok: boolean }>
  local_proxies: Array<{ port: number; kinds: string[]; url: string; label: string }>
  targets: NetworkTarget[]
  recommendation: NetworkRecommendation
}

const base = '/api/settings/network'
export const networkKeys = { settings: () => ['settings', 'network'] as const }

export function useNetworkSettings() {
  return useQuery({ queryKey: networkKeys.settings(), queryFn: () => api<NetworkSettings>(base) })
}

export function useSaveNetworkSettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: NetworkSettingsInput) =>
      api<NetworkSettings>(base, { method: 'PUT', body: JSON.stringify(body) }),
    onSuccess: (data) => qc.setQueryData(networkKeys.settings(), data),
  })
}

export function useDetectNetwork() {
  // Probes run in parallel on the server (git ls-remote can take ~15 s); allow 60 s.
  return useMutation({ mutationFn: () => api<NetworkReport>(`${base}/detect`, { method: 'POST', body: '{}' }, undefined, 60_000) })
}

export function useApplyRecommended() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () =>
      api<{ settings: NetworkSettings; recommendation: NetworkRecommendation; report: NetworkReport }>(
        `${base}/apply-recommended`, { method: 'POST', body: '{}' }, undefined, 120_000,
      ),
    onSuccess: (data) => qc.setQueryData(networkKeys.settings(), data.settings),
  })
}
