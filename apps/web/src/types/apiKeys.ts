/** Settings → API 密钥. The server never sends a key back: only status and its last four characters. */
export type ApiKeySource = 'settings' | 'env' | 'none'

export interface ApiKeyStatus {
  provider: string
  label: string
  purpose: string
  required: boolean
  testable: boolean
  console_url: string
  configured: boolean
  source: ApiKeySource
  masked: string | null
  updated_at: string | null
  env_fallback: boolean
}

export interface ApiKeyListResponse {
  providers: ApiKeyStatus[]
}

export type ApiKeyTestStatus = 'ok' | 'quota' | 'rate_limited' | 'auth' | 'not_configured' | 'unsupported' | 'network' | 'error'

export interface ApiKeyTestResult {
  ok: boolean
  status: ApiKeyTestStatus
  message: string
  latency_ms: number | null
}
