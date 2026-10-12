import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api, isApiConfigured, MOError } from './client'

describe('api client', () => {
  it('reports configuration presence without exposing the configured value', () => {
    expect(typeof isApiConfigured()).toBe('boolean')
  })
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('fails a hanging request with a safe retryable timeout error', async () => {
    vi.useFakeTimers()
    vi.mocked(fetch).mockImplementation(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('aborted', 'AbortError'))
          })
        }),
    )

    const request = api('/api/conversations', undefined, undefined, 25)
    const rejected = expect(request).rejects.toMatchObject({
      errorCode: 'transport_timeout',
      retryable: true,
    })
    await vi.advanceTimersByTimeAsync(25)

    await rejected
  })

  it('returns undefined for a successful 204 response', async () => {
    vi.mocked(fetch).mockResolvedValue(new Response(null, { status: 204 }))

    await expect(api<void>('/api/resource', { method: 'DELETE' })).resolves.toBeUndefined()
  })

  it('copies only declared safe error fields from a response body', async () => {
    vi.mocked(fetch).mockResolvedValue(
      Response.json(
        {
          error: 'TURN_ALREADY_RUNNING',
          detail: 'The conversation action conflicts with persisted state',
          resolution: 'Wait for the active turn or resolve its user action',
          retryable: false,
          next_action: 'reload_conversation',
          raw_body: { token: 'must-not-survive' },
          stack: 'must-not-survive',
          path: 'D:\\private\\runtime',
          secret: 'must-not-survive',
        },
        { status: 409 },
      ),
    )

    const caught = await api('/api/conversations/conversation-1/messages').catch(
      (error: unknown) => error,
    )

    expect(caught).toBeInstanceOf(MOError)
    expect(caught).toMatchObject({
      status: 409,
      errorCode: 'TURN_ALREADY_RUNNING',
      detail: 'The conversation action conflicts with persisted state',
      resolution: 'Wait for the active turn or resolve its user action',
      retryable: false,
      nextAction: 'reload_conversation',
    })
    expect(caught).not.toHaveProperty('raw_body')
    expect(caught).not.toHaveProperty('body')
    expect(caught).not.toHaveProperty('path')
    expect(caught).not.toHaveProperty('secret')
    expect((caught as Error).stack).not.toContain('must-not-survive')
  })

  it('leaves forward-compatible optional error fields undefined when absent', async () => {
    vi.mocked(fetch).mockResolvedValue(
      Response.json(
        {
          error: 'CONVERSATION_NOT_FOUND',
          detail: 'Conversation not found',
          resolution: 'Select an existing conversation',
          retryable: false,
        },
        { status: 404 },
      ),
    )

    const caught = await api('/api/conversations/missing').catch(
      (error: unknown) => error,
    )

    expect(caught).toBeInstanceOf(MOError)
    expect(caught).toMatchObject({
      resolution: 'Select an existing conversation',
      retryable: false,
    })
    expect((caught as MOError).nextAction).toBeUndefined()
  })

  it('reads code, title, and required inputs from problem+json', async () => {
    vi.mocked(fetch).mockResolvedValue(
      new Response(
        JSON.stringify({
          type: 'https://mo.local/problems/recovery_ack_required',
          title: '该动作需要确认可能的重复扣费',
          status: 428,
          code: 'RECOVERY_ACK_REQUIRED',
          required_inputs: ['charge_ack'],
          decision_token: 'must-not-survive',
        }),
        { status: 428, headers: { 'content-type': 'application/problem+json' } },
      ),
    )

    const caught = await api('/api/tasks/task-1/decisions', { method: 'POST' }).catch(
      (error: unknown) => error,
    )

    expect(caught).toBeInstanceOf(MOError)
    expect(caught).toMatchObject({
      status: 428,
      errorCode: 'RECOVERY_ACK_REQUIRED',
      detail: '该动作需要确认可能的重复扣费',
      requiredInputs: ['charge_ack'],
    })
    expect(caught).not.toHaveProperty('decision_token')
  })
})
