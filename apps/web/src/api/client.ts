const BASE = import.meta.env.VITE_API_BASE_URL as string | undefined

export const DEFAULT_API_TIMEOUT_MS = 10_000
/** Report/section/artifact regeneration runs model calls synchronously (typically 40-90 s). */
export const REGENERATION_TIMEOUT_MS = 15 * 60_000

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
  readonly requiredInputs?: string[]

  constructor(
    status: number,
    errorCode: string,
    detail: unknown,
    actionable: Pick<
      MOErrorBody,
      'resolution' | 'retryable' | 'next_action' | 'required_inputs'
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
    this.requiredInputs = actionable.required_inputs
  }
}

export interface MOErrorBody {
  error?: string
  detail?: unknown
  resolution?: string
  retryable?: boolean
  next_action?: string
  required_inputs?: string[]
}

function stringList(value: unknown): string[] | undefined {
  if (!Array.isArray(value)) return undefined
  return value.filter((item): item is string => typeof item === 'string')
}

async function toMOError(res: Response): Promise<MOError> {
  let body: MOErrorBody = {}
  const problem = (res.headers.get('content-type') ?? '').includes('application/problem+json')
  try {
    const parsed: unknown = await res.json()
    if (typeof parsed === 'object' && parsed !== null && !Array.isArray(parsed)) {
      const candidate = parsed as Record<string, unknown>
      body = problem
        ? {
            error: typeof candidate.code === 'string' ? candidate.code : undefined,
            detail: typeof candidate.title === 'string' ? candidate.title : undefined,
            next_action:
              typeof candidate.next_action === 'string' ? candidate.next_action : undefined,
            required_inputs: stringList(candidate.required_inputs),
          }
        : {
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
      required_inputs: body.required_inputs,
    },
  )
}

export async function api<T>(
  path: string,
  init?: RequestInit,
  expectedStatus?: number,
  timeoutMs = DEFAULT_API_TIMEOUT_MS,
): Promise<T> {
  const timeoutController = new AbortController()
  const callerSignal = init?.signal
  let didTimeout = false
  const timeoutId = globalThis.setTimeout(() => {
    didTimeout = true
    timeoutController.abort()
  }, timeoutMs)
  const abortFromCaller = () => timeoutController.abort(callerSignal?.reason)

  if (callerSignal?.aborted) {
    abortFromCaller()
  } else {
    callerSignal?.addEventListener('abort', abortFromCaller, { once: true })
  }

  try {
    const res = await fetch(`${BASE ?? ''}${path}`, {
      headers: { 'Content-Type': 'application/json', ...init?.headers },
      ...init,
      signal: timeoutController.signal,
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
  } catch (error) {
    if (didTimeout) {
      throw new MOError(0, 'transport_timeout', 'Agent service timed out', {
        resolution: 'Retry after confirming the Agent service is running',
        retryable: true,
      })
    }
    throw error
  } finally {
    globalThis.clearTimeout(timeoutId)
    callerSignal?.removeEventListener('abort', abortFromCaller)
  }
}

export function getApiBaseUrl(): string {
  return BASE ?? ''
}

export function isApiConfigured(): boolean {
  return Boolean(BASE)
}
