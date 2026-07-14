const BASE = import.meta.env.VITE_API_BASE_URL as string | undefined

if (!BASE) {
  console.warn(
    'VITE_API_BASE_URL is not set; API calls may fail. Set it in apps/web/.env',
  )
}

export class MOError extends Error {
  readonly status: number
  readonly errorCode: string
  readonly detail: unknown
  readonly resolution?: string
  readonly retryable?: boolean
  readonly nextAction?: string

  constructor(
    status: number,
    errorCode: string,
    detail: unknown,
    actionable: Pick<
      MOErrorBody,
      'resolution' | 'retryable' | 'next_action'
    > = {},
  ) {
    const message =
      typeof detail === 'string'
        ? detail
        : errorCode || `Request failed with status ${status}`
    super(message)
    this.name = 'MOError'
    this.status = status
    this.errorCode = errorCode
    this.detail = detail
    this.resolution = actionable.resolution
    this.retryable = actionable.retryable
    this.nextAction = actionable.next_action
  }
}

export interface MOErrorBody {
  error?: string
  detail?: unknown
  resolution?: string
  retryable?: boolean
  next_action?: string
}

async function toMOError(res: Response): Promise<MOError> {
  let body: MOErrorBody = {}
  try {
    const parsed: unknown = await res.json()
    if (typeof parsed === 'object' && parsed !== null && !Array.isArray(parsed)) {
      const candidate = parsed as Record<string, unknown>
      body = {
        error: typeof candidate.error === 'string' ? candidate.error : undefined,
        detail: candidate.detail,
        resolution:
          typeof candidate.resolution === 'string' ? candidate.resolution : undefined,
        retryable:
          typeof candidate.retryable === 'boolean' ? candidate.retryable : undefined,
        next_action:
          typeof candidate.next_action === 'string' ? candidate.next_action : undefined,
      }
    }
  } catch {
    /* ignore parse errors */
  }
  return new MOError(
    res.status,
    body.error ?? 'request_failed',
    body.detail ?? res.statusText,
    {
      resolution: body.resolution,
      retryable: body.retryable,
      next_action: body.next_action,
    },
  )
}

export async function api<T>(
  path: string,
  init?: RequestInit,
  expectedStatus?: number,
): Promise<T> {
  const url = `${BASE ?? ''}${path}`
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...init?.headers },
    ...init,
  })
  if (!res.ok) {
    throw await toMOError(res)
  }
  if (expectedStatus !== undefined && res.status !== expectedStatus) {
    throw new MOError(
      res.status,
      'unexpected_status',
      `Expected status ${expectedStatus} but received ${res.status}`,
    )
  }
  if (res.status === 204) {
    return undefined as T
  }
  return res.json() as Promise<T>
}

export function getApiBaseUrl(): string {
  return BASE ?? ''
}

export function isApiConfigured(): boolean {
  return Boolean(BASE)
}
