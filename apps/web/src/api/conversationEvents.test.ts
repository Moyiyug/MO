import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { createElement, type ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { conversationKeys } from '@/api/conversations'
import { useConversationStream } from '@/features/agent/stream/useConversationStream'
import {
  MESSAGE_LIST_QUERY_CONSTRAINTS,
  type Conversation,
  type ConversationEvent,
  type ConversationMessage,
  type MessagePage,
} from '@/types/agent'

import { subscribeConversationEvents } from './conversationEvents'

type Listener = EventListenerOrEventListenerObject

class MockEventSource {
  static instances: MockEventSource[] = []

  readonly url: string
  readonly close = vi.fn()
  onopen: ((event: Event) => void) | null = null
  onerror: ((event: Event) => void) | null = null
  private readonly listeners = new Map<string, Set<Listener>>()

  constructor(url: string | URL) {
    this.url = String(url)
    MockEventSource.instances.push(this)
  }

  addEventListener(type: string, listener: Listener) {
    const listeners = this.listeners.get(type) ?? new Set<Listener>()
    listeners.add(listener)
    this.listeners.set(type, listeners)
  }

  removeEventListener(type: string, listener: Listener) {
    this.listeners.get(type)?.delete(listener)
  }

  open() {
    this.onopen?.(new Event('open'))
  }

  error() {
    this.onerror?.(new Event('error'))
  }

  emit(type: string, data: unknown) {
    const message = new MessageEvent(type, { data: JSON.stringify(data) })
    for (const listener of this.listeners.get(type) ?? []) {
      if (typeof listener === 'function') listener(message)
      else listener.handleEvent(message)
    }
  }
}

function pathAndSearch(value: string | URL | Request): string {
  const url = new URL(String(value), 'http://mo.test')
  return `${url.pathname}${url.search}`
}

function expectFetchPathAt(index: number, expected: string) {
  const calls = vi.mocked(fetch).mock.calls
  const call = index < 0 ? calls.at(index) : calls[index]
  expect(pathAndSearch(call?.[0] as string)).toBe(expected)
  expect(call?.[1]).toEqual(
    expect.objectContaining({
      headers: { 'Content-Type': 'application/json' },
      signal: expect.any(AbortSignal),
    }),
  )
}

function event(
  seq: number,
  eventType: ConversationEvent['event_type'],
  payload: Record<string, unknown> = {},
): ConversationEvent {
  return {
    id: `event-${seq}`,
    conversation_id: 'conversation /?#',
    seq,
    event_type: eventType,
    payload,
    created_at: '2026-07-13T00:00:00Z',
  }
}

function assistantMessage(
  seq: number,
  overrides: Partial<ConversationMessage> = {},
): ConversationMessage {
  return {
    id: `message-${seq}`,
    conversation_id: 'conversation /?#',
    seq,
    role: 'assistant',
    content: `message ${seq}`,
    turn_id: `turn-${seq}`,
    tool_call_id: null,
    task_id: null,
    evidence_ids: [],
    idempotency_key: null,
    input_fingerprint: null,
    created_at: '2026-07-13T00:00:00Z',
    ...overrides,
  }
}

function page(items: ConversationMessage[], nextCursor: string | null): MessagePage {
  return { items, next_cursor: nextCursor }
}

function mockJson(body: unknown) {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json(body))
}

async function flushPromises() {
  await act(async () => {
    for (let index = 0; index < 250; index += 1) await Promise.resolve()
  })
}

function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
}

function makeWrapper(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: queryClient }, children)
  }
}

describe('subscribeConversationEvents', () => {
  beforeEach(() => {
    MockEventSource.instances = []
    vi.stubGlobal('EventSource', MockEventSource)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('encodes the conversation ID and sends the supplied since cursor', () => {
    const subscription = subscribeConversationEvents('conversation /?#', 17, {
      onEvent: vi.fn(),
    })

    expect(pathAndSearch(MockEventSource.instances[0]?.url ?? '')).toBe(
      '/api/conversations/conversation%20%2F%3F%23/events?since=17',
    )

    subscription.close()
    expect(MockEventSource.instances[0]?.close).toHaveBeenCalledOnce()
  })

  it('parses every backend named event and ignores heartbeat pings', () => {
    const onEvent = vi.fn()
    subscribeConversationEvents('conversation-1', 0, { onEvent })
    const source = MockEventSource.instances[0]!
    const delta = event(1, 'assistant.delta', {
      turn_id: 'turn-1',
      delta: 'hello',
    })
    const waiting = event(2, 'waiting_user', { approval_id: 'approval-1' })

    source.emit('assistant.delta', delta)
    source.emit('waiting_user', waiting)
    source.emit('ping', {})

    expect(onEvent).toHaveBeenNthCalledWith(1, delta)
    expect(onEvent).toHaveBeenNthCalledWith(2, waiting)
    expect(onEvent).toHaveBeenCalledTimes(2)
  })

  it('closes native auto-reconnect before reporting a transport error', () => {
    const order: string[] = []
    const onError = vi.fn(() => order.push('error'))
    subscribeConversationEvents('conversation-1', 0, { onEvent: vi.fn(), onError })
    const source = MockEventSource.instances[0]!
    source.close.mockImplementation(() => order.push('close'))

    source.error()

    expect(order).toEqual(['close', 'error'])
  })
})

describe('useConversationStream', () => {
  beforeEach(() => {
    MockEventSource.instances = []
    vi.stubGlobal('EventSource', MockEventSource)
    vi.stubGlobal('fetch', vi.fn())
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('does not connect without a real conversation ID', () => {
    const queryClient = makeQueryClient()
    const { result } = renderHook(() => useConversationStream(undefined), {
      wrapper: makeWrapper(queryClient),
    })

    expect(MockEventSource.instances).toHaveLength(0)
    expect(result.current.connection).toBe('idle')
  })

  it('closes on ID change and unmount', () => {
    const queryClient = makeQueryClient()
    const { rerender, unmount } = renderHook(
      ({ conversationId }: { conversationId?: string }) =>
        useConversationStream(conversationId),
      {
        initialProps: { conversationId: 'conversation-1' },
        wrapper: makeWrapper(queryClient),
      },
    )
    const first = MockEventSource.instances[0]!

    rerender({ conversationId: 'conversation-2' })
    expect(first.close).toHaveBeenCalled()
    expect(MockEventSource.instances[1]?.url).toContain(
      '/api/conversations/conversation-2/events?since=0',
    )

    const second = MockEventSource.instances[1]!
    unmount()
    expect(second.close).toHaveBeenCalled()
  })

  it('waits for an inactive message query to contain the completed message', async () => {
    const queryClient = makeQueryClient()
    let finishReconciliation!: () => void
    const reconciliation = new Promise<void>((resolve) => {
      finishReconciliation = resolve
    })
    const invalidate = vi
      .spyOn(queryClient, 'invalidateQueries')
      .mockImplementation(() => reconciliation)
    const { result } = renderHook(
      () => useConversationStream('conversation /?#'),
      { wrapper: makeWrapper(queryClient) },
    )
    const source = MockEventSource.instances[0]!

    act(() => {
      source.emit(
        'assistant.delta',
        event(1, 'assistant.delta', {
          turn_id: 'turn-1',
          delta: 'draft',
        }),
      )
      source.emit(
        'assistant.completed',
        event(2, 'assistant.completed', {
          turn_id: 'turn-1',
          message_id: 'message-1',
        }),
      )
    })

    expect(result.current.draftByTurn['turn-1']).toBe('draft')
    expect(invalidate).toHaveBeenCalledWith({
      queryKey: conversationKeys.messages('conversation /?#'),
    })

    await act(async () => {
      finishReconciliation()
      await reconciliation
    })
    expect(result.current.draftByTurn['turn-1']).toBe('draft')

    act(() => {
      queryClient.setQueryData(
        conversationKeys.messageList('conversation /?#'),
        {
          items: [
            {
              id: 'message-1',
              conversation_id: 'conversation /?#',
              seq: 2,
              role: 'assistant',
              content: 'draft',
              turn_id: 'turn-1',
              tool_call_id: null,
              task_id: null,
              evidence_ids: [],
              idempotency_key: null,
              input_fingerprint: null,
              created_at: '2026-07-13T00:00:00Z',
            },
          ],
          next_cursor: null,
        },
      )
    })
    expect(result.current.draftByTurn['turn-1']).toBeUndefined()
  })

  it('uses the completed message sequence to reconcile and merge beyond 200 immediately', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData<Pick<Conversation, 'last_message_seq'>>(conversationKeys.detail('conversation /?#'), {
      last_message_seq: 200,
    })
    const timelineKey = [
      ...conversationKeys.messages('conversation /?#'),
      'timeline',
      200,
    ] as const
    queryClient.setQueryData(timelineKey, {
      pages: [page([assistantMessage(200)], null)],
      pageParams: [200],
    })
    queryClient.setQueryData(
      conversationKeys.messageList('conversation /?#'),
      page(
        Array.from({ length: 50 }, (_, index) => assistantMessage(index + 1)),
        '50',
      ),
    )
    mockJson(
      page(
        [assistantMessage(201, { id: 'completed-201', turn_id: 'turn-final' })],
        null,
      ),
    )
    const { result } = renderHook(
      () => useConversationStream('conversation /?#'),
      { wrapper: makeWrapper(queryClient) },
    )
    const source = MockEventSource.instances[0]!

    act(() => {
      source.emit(
        'assistant.delta',
        event(1, 'assistant.delta', {
          turn_id: 'turn-final',
          delta: 'long conversation draft',
        }),
      )
      source.emit(
        'assistant.completed',
        event(2, 'assistant.completed', { message_id: 'completed-201', message_seq: 201 }),
      )
    })
    await flushPromises()

    const maxLimit = MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max
    expectFetchPathAt(
      0,
      `/api/conversations/conversation%20%2F%3F%23/messages?limit=${maxLimit}&cursor=200`,
    )
    expect(result.current.draftByTurn['turn-final']).toBeUndefined()
    expect(result.current.completedMessageId).toBe('completed-201')
    const timeline = queryClient.getQueryData<{
      pages: MessagePage[]
    }>(timelineKey)
    expect(timeline?.pages.flatMap((item) => item.items)).toContainEqual(
      expect.objectContaining({ id: 'completed-201', seq: 201 }),
    )
  })

  it('does not announce completed replies from the initial history replay', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData<Pick<Conversation, 'last_message_seq'>>(conversationKeys.detail('conversation /?#'), {
      last_message_seq: 4,
    })
    queryClient.setQueryData(
      conversationKeys.messageList('conversation /?#'),
      page([assistantMessage(4)], null),
    )
    const { result } = renderHook(() => useConversationStream('conversation /?#'), {
      wrapper: makeWrapper(queryClient),
    })

    act(() => {
      const source = MockEventSource.instances[0]!
      source.emit('assistant.delta', event(2, 'assistant.delta', { turn_id: 'turn-4', delta: 'historical reply' }))
      source.emit('assistant.completed', event(3, 'assistant.completed', { message_id: 'message-4' }))
    })
    await flushPromises()
    expect(result.current.draftByTurn).toEqual({})
    expect(result.current.completedMessageId).toBeUndefined()
  })

  it('waits for detail revalidation before using a stale opening message sequence', async () => {
    const queryClient = makeQueryClient()
    const detailKey = conversationKeys.detail('conversation /?#')
    queryClient.setQueryData<Pick<Conversation, 'last_message_seq'>>(detailKey, { last_message_seq: 3 })
    let resolveDetail!: (detail: Pick<Conversation, 'last_message_seq'>) => void
    const detailRequest = queryClient.fetchQuery({
      queryKey: detailKey,
      queryFn: () => new Promise<Pick<Conversation, 'last_message_seq'>>((resolve) => { resolveDetail = resolve }),
      staleTime: 0,
    })
    const listKey = conversationKeys.messageList('conversation /?#')
    queryClient.setQueryData(listKey, page([assistantMessage(4), assistantMessage(5)], null))
    const { result } = renderHook(() => useConversationStream('conversation /?#'), {
      wrapper: makeWrapper(queryClient),
    })
    const source = MockEventSource.instances[0]!
    act(() => {
      source.emit('assistant.delta', event(2, 'assistant.delta', { turn_id: 'turn-4', delta: 'historical reply' }))
      source.emit('assistant.completed', event(3, 'assistant.completed', { message_id: 'message-4' }))
    })
    await flushPromises()
    expect(result.current.draftByTurn).toEqual({})
    expect(result.current.completedMessageId).toBeUndefined()

    await act(async () => {
      resolveDetail({ last_message_seq: 5 })
      await detailRequest
    })
    act(() => {
      source.emit('assistant.delta', event(4, 'assistant.delta', { turn_id: 'turn-5', delta: 'another historical reply' }))
      source.emit('assistant.completed', event(5, 'assistant.completed', { message_id: 'message-5' }))
    })
    await flushPromises()
    expect(result.current.completedMessageId).toBeUndefined()
    expect(MockEventSource.instances).toHaveLength(1)
  })

  it('uses the first detail received after opening a cold event connection', async () => {
    const queryClient = makeQueryClient()
    const { result } = renderHook(() => useConversationStream('conversation /?#'), {
      wrapper: makeWrapper(queryClient),
    })
    const source = MockEventSource.instances[0]!
    const detailKey = conversationKeys.detail('conversation /?#')
    act(() => {
      queryClient.setQueryData<Pick<Conversation, 'last_message_seq'>>(detailKey, { last_message_seq: 4 })
      source.emit('assistant.delta', event(2, 'assistant.delta', { turn_id: 'turn-5', delta: 'new reply' }))
      queryClient.setQueryData<Pick<Conversation, 'last_message_seq'>>(detailKey, { last_message_seq: 5 })
      queryClient.setQueryData(conversationKeys.messageList('conversation /?#'), page([assistantMessage(5)], null))
      source.emit('assistant.completed', event(3, 'assistant.completed', { message_id: 'message-5' }))
    })
    await flushPromises()
    expect(result.current.completedMessageId).toBe('message-5')
    expect(MockEventSource.instances).toHaveLength(1)
  })

  it('scans from offset zero when cached message pages are discontinuous', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData(
      conversationKeys.messageList('conversation /?#'),
      page(
        Array.from({ length: 50 }, (_, index) => assistantMessage(index + 1)),
        '50',
      ),
    )
    queryClient.setQueryData(
      conversationKeys.messageList('conversation /?#', {
        limit: 50,
        cursor: 200,
      }),
      page(
        Array.from({ length: 50 }, (_, index) => assistantMessage(index + 201)),
        '250',
      ),
    )
    mockJson(
      page(
        [assistantMessage(100, { id: 'completed-100', turn_id: 'turn-gap' })],
        null,
      ),
    )
    const { result } = renderHook(
      () => useConversationStream('conversation /?#'),
      { wrapper: makeWrapper(queryClient) },
    )

    act(() => {
      MockEventSource.instances[0]!.emit(
        'assistant.delta',
        event(1, 'assistant.delta', { turn_id: 'turn-gap', delta: 'gap draft' }),
      )
      MockEventSource.instances[0]!.emit(
        'assistant.completed',
        event(2, 'assistant.completed', { message_id: 'completed-100' }),
      )
    })
    await flushPromises()

    expectFetchPathAt(
      0,
      `/api/conversations/conversation%20%2F%3F%23/messages?limit=${MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max}`,
    )
    expect(result.current.draftByTurn['turn-gap']).toBeUndefined()
  })

  it('stops a continuously advancing reconciliation at the hard page limit', async () => {
    const queryClient = makeQueryClient()
    for (let pageIndex = 0; pageIndex < 50; pageIndex += 1) {
      const start = pageIndex * MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max
      mockJson(
        page(
          Array.from(
            { length: MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max },
            (_, index) => assistantMessage(start + index + 1),
          ),
          String(start + MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max),
        ),
      )
    }
    const { result } = renderHook(
      () => useConversationStream('conversation /?#'),
      { wrapper: makeWrapper(queryClient) },
    )

    act(() => {
      MockEventSource.instances[0]!.emit(
        'assistant.delta',
        event(1, 'assistant.delta', {
          turn_id: 'turn-beyond-limit',
          delta: 'bounded draft',
        }),
      )
      MockEventSource.instances[0]!.emit(
        'assistant.completed',
        event(2, 'assistant.completed', { message_id: 'message-10001' }),
      )
    })
    await flushPromises()

    expect(fetch).toHaveBeenCalledTimes(50)
    expectFetchPathAt(
      -1,
      `/api/conversations/conversation%20%2F%3F%23/messages?limit=${MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max}&cursor=9800`,
    )
    expect(result.current.draftByTurn['turn-beyond-limit']).toBe('bounded draft')
  })

  it('coalesces replayed completions into one single-flight page scan', async () => {
    const queryClient = makeQueryClient()
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries')
    mockJson(
      page(
        [
          assistantMessage(1, { id: 'completed-a', turn_id: 'turn-a' }),
          assistantMessage(2, { id: 'completed-b', turn_id: 'turn-b' }),
        ],
        null,
      ),
    )
    const { result } = renderHook(
      () => useConversationStream('conversation /?#'),
      { wrapper: makeWrapper(queryClient) },
    )

    act(() => {
      const source = MockEventSource.instances[0]!
      source.emit(
        'assistant.delta',
        event(1, 'assistant.delta', { turn_id: 'turn-a', delta: 'a' }),
      )
      source.emit(
        'assistant.delta',
        event(2, 'assistant.delta', { turn_id: 'turn-b', delta: 'b' }),
      )
      source.emit(
        'assistant.completed',
        event(3, 'assistant.completed', { message_id: 'completed-a' }),
      )
      source.emit(
        'assistant.completed',
        event(4, 'assistant.completed', { message_id: 'completed-b' }),
      )
    })
    await flushPromises()

    expect(invalidate).toHaveBeenCalledTimes(1)
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(result.current.draftByTurn).toEqual({})
  })

  it('explicitly requests persisted messages when the message query is inactive', async () => {
    const queryClient = makeQueryClient()
    mockJson(
      page(
        [assistantMessage(1, { id: 'completed-1', turn_id: 'turn-1' })],
        null,
      ),
    )
    const { result } = renderHook(
      () => useConversationStream('conversation /?#'),
      { wrapper: makeWrapper(queryClient) },
    )
    const source = MockEventSource.instances[0]!

    act(() => {
      source.emit(
        'assistant.delta',
        event(1, 'assistant.delta', { turn_id: 'turn-1', delta: 'draft' }),
      )
      source.emit(
        'assistant.completed',
        event(2, 'assistant.completed', { message_id: 'completed-1' }),
      )
    })
    await flushPromises()

    expectFetchPathAt(
      0,
      `/api/conversations/conversation%20%2F%3F%23/messages?limit=${MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max}`,
    )
    expect(result.current.draftByTurn['turn-1']).toBeUndefined()
  })

  it('keeps the draft when persisted-message reconciliation fails', async () => {
    const queryClient = makeQueryClient()
    vi.mocked(fetch).mockRejectedValueOnce(new Error('offline'))
    const { result } = renderHook(
      () => useConversationStream('conversation /?#'),
      { wrapper: makeWrapper(queryClient) },
    )
    const source = MockEventSource.instances[0]!

    act(() => {
      source.emit(
        'assistant.delta',
        event(1, 'assistant.delta', { turn_id: 'turn-1', delta: 'draft' }),
      )
      source.emit(
        'assistant.completed',
        event(2, 'assistant.completed', { message_id: 'completed-1' }),
      )
    })
    await flushPromises()

    expect(result.current.draftByTurn['turn-1']).toBe('draft')
  })

  it('does not let an old conversation reconciliation clear the new conversation draft', async () => {
    const queryClient = makeQueryClient()
    let resolveOldFetch!: (response: Response) => void
    vi.mocked(fetch).mockReturnValueOnce(
      new Promise<Response>((resolve) => {
        resolveOldFetch = resolve
      }),
    )
    const { result, rerender } = renderHook(
      ({ conversationId }: { conversationId: string }) =>
        useConversationStream(conversationId),
      {
        initialProps: { conversationId: 'conversation-1' },
        wrapper: makeWrapper(queryClient),
      },
    )

    act(() => {
      MockEventSource.instances[0]!.emit(
        'assistant.delta',
        event(1, 'assistant.delta', { turn_id: 'shared-turn', delta: 'old' }),
      )
      MockEventSource.instances[0]!.emit(
        'assistant.completed',
        event(2, 'assistant.completed', { message_id: 'old-completed' }),
      )
    })
    await flushPromises()
    expect(fetch).toHaveBeenCalledTimes(1)

    rerender({ conversationId: 'conversation-2' })
    act(() => {
      MockEventSource.instances[1]!.emit(
        'assistant.delta',
        event(1, 'assistant.delta', { turn_id: 'shared-turn', delta: 'new' }),
      )
      resolveOldFetch(
        Response.json(
          page(
            [
              assistantMessage(1, {
                id: 'old-completed',
                conversation_id: 'conversation-1',
                turn_id: 'shared-turn',
              }),
            ],
            null,
          ),
        ),
      )
    })
    await flushPromises()

    expect(result.current.draftByTurn['shared-turn']).toBe('new')
  })

  it('ignores duplicate completed events before invalidation or fetch side effects', async () => {
    const queryClient = makeQueryClient()
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries')
    mockJson(page([], null))
    renderHook(() => useConversationStream('conversation /?#'), {
      wrapper: makeWrapper(queryClient),
    })
    const source = MockEventSource.instances[0]!
    const completed = event(2, 'assistant.completed', {
      message_id: 'completed-1',
    })

    act(() => {
      source.emit('assistant.completed', completed)
      source.emit('assistant.completed', completed)
    })
    await flushPromises()

    expect(invalidate).toHaveBeenCalledTimes(1)
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it('reconnects with bounded backoff from the last confirmed sequence', () => {
    const queryClient = makeQueryClient()
    const { result } = renderHook(
      () => useConversationStream('conversation-1'),
      { wrapper: makeWrapper(queryClient) },
    )
    let source = MockEventSource.instances[0]!

    act(() => {
      source.emit('turn.status', event(7, 'turn.status', { status: 'running' }))
      source.error()
    })
    expect(result.current.connection).toBe('reconnecting')
    expect(fetch).not.toHaveBeenCalled()

    act(() => vi.advanceTimersByTime(499))
    expect(MockEventSource.instances).toHaveLength(1)
    act(() => vi.advanceTimersByTime(1))
    expect(MockEventSource.instances[1]?.url).toContain('events?since=7')

    const expectedDelays = [1_000, 2_000, 4_000, 8_000, 8_000]
    for (const delay of expectedDelays) {
      source = MockEventSource.instances.at(-1)!
      act(() => source.error())
      act(() => vi.advanceTimersByTime(delay - 1))
      const countBeforeReconnect = MockEventSource.instances.length
      act(() => vi.advanceTimersByTime(1))
      expect(MockEventSource.instances).toHaveLength(countBeforeReconnect + 1)
      expect(MockEventSource.instances.at(-1)?.url).toContain('events?since=7')
    }
    expect(fetch).not.toHaveBeenCalled()
  })
})
