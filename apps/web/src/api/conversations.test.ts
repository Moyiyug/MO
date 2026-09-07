import {
  QueryClient,
  QueryClientProvider,
} from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import { createElement, type ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type {
  ApprovalDecisionResponse,
  Conversation,
  ConversationPage,
  MessageAcceptedResponse,
  MessagePage,
} from '@/types/agent'

import {
  archiveConversation,
  conversationKeys,
  createConversation,
  decideConversationApproval,
  fetchConversation,
  fetchConversationMessages,
  fetchConversations,
  submitConversationMessage,
  useArchiveConversation,
  useConversation,
  useConversationMessages,
  useCreateConversation,
  useDecideConversationApproval,
  useSubmitConversationMessage,
} from './conversations'

const conversation: Conversation = {
  id: 'conversation /?#',
  title: 'Agent conversation',
  status: 'idle',
  last_message_seq: 0,
  last_event_seq: 0,
  active_turn_id: null,
  created_at: '2026-07-13T00:00:00Z',
  updated_at: '2026-07-13T00:00:00Z',
  archived_at: null,
}

const conversationPage: ConversationPage = {
  items: [conversation],
  next_cursor: null,
}

const messagePage: MessagePage = {
  items: [],
  next_cursor: null,
}

const messageAccepted: MessageAcceptedResponse = {
  conversation_id: conversation.id,
  message_id: 'message-1',
  turn_id: 'turn-1',
  status: 'accepted',
}

const approvalDecision: ApprovalDecisionResponse = {
  conversation_id: conversation.id,
  approval_id: 'approval /?#',
  turn_id: 'turn-1',
  status: 'approved',
}

function mockJson(body: unknown, status = 200) {
  vi.mocked(fetch).mockResolvedValueOnce(Response.json(body, { status }))
}

function expectLastFetch(path: string, init: RequestInit) {
  const [input, actualInit] = vi.mocked(fetch).mock.calls.at(-1) ?? []
  const url = new URL(String(input), 'http://mo.test')
  expect(`${url.pathname}${url.search}`).toBe(path)
  expect(actualInit).toEqual(expect.objectContaining(init))
  expect(actualInit?.signal).toBeInstanceOf(AbortSignal)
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

describe('conversation HTTP API', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('creates a conversation with the exact request body', async () => {
    mockJson(conversation, 201)

    await expect(createConversation({ title: 'Agent conversation' })).resolves.toEqual(
      conversation,
    )
    expectLastFetch('/api/conversations', {
      headers: { 'Content-Type': 'application/json' },
      method: 'POST',
      body: JSON.stringify({ title: 'Agent conversation' }),
    })
  })

  it('lists conversations with the shared default limit', async () => {
    mockJson(conversationPage)

    await expect(fetchConversations()).resolves.toEqual(conversationPage)
    expectLastFetch('/api/conversations?limit=20', {
      headers: { 'Content-Type': 'application/json' },
    })
  })

  it('encodes a conversation ID when fetching its detail', async () => {
    mockJson(conversation)

    await expect(fetchConversation(conversation.id)).resolves.toEqual(conversation)
    expectLastFetch('/api/conversations/conversation%20%2F%3F%23', {
      headers: { 'Content-Type': 'application/json' },
    })
  })

  it('lists messages with an encoded ID and the shared default limit', async () => {
    mockJson(messagePage)

    await expect(fetchConversationMessages(conversation.id)).resolves.toEqual(messagePage)
    expectLastFetch(
      '/api/conversations/conversation%20%2F%3F%23/messages?limit=50',
      { headers: { 'Content-Type': 'application/json' } },
    )
  })

  it('submits content and a caller-generated idempotency key exactly', async () => {
    mockJson(messageAccepted, 202)
    const payload = {
      content: 'Continue the research task',
      idempotency_key: 'message:conversation-1:uuid-1',
    }

    await expect(submitConversationMessage(conversation.id, payload)).resolves.toEqual(
      messageAccepted,
    )
    expectLastFetch(
      '/api/conversations/conversation%20%2F%3F%23/messages',
      {
        headers: { 'Content-Type': 'application/json' },
        method: 'POST',
        body: JSON.stringify(payload),
      },
    )
  })

  it('submits an approval decision and caller-generated idempotency key exactly', async () => {
    mockJson(approvalDecision)
    const payload = {
      decision: 'approve' as const,
      idempotency_key: 'approval:approval-1:uuid-1',
    }

    await expect(
      decideConversationApproval(conversation.id, approvalDecision.approval_id, payload),
    ).resolves.toEqual(approvalDecision)
    expectLastFetch(
      '/api/conversations/conversation%20%2F%3F%23/approvals/approval%20%2F%3F%23',
      {
        headers: { 'Content-Type': 'application/json' },
        method: 'POST',
        body: JSON.stringify(payload),
      },
    )
  })

  it('archives only after receiving a successful 204 response', async () => {
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 204 }))

    await expect(archiveConversation(conversation.id)).resolves.toBeUndefined()
    expectLastFetch('/api/conversations/conversation%20%2F%3F%23', {
      headers: { 'Content-Type': 'application/json' },
      method: 'DELETE',
    })
  })

  it('rejects a successful non-204 archive response', async () => {
    mockJson({ archived: true })

    await expect(archiveConversation(conversation.id)).rejects.toMatchObject({
      status: 200,
      errorCode: 'unexpected_status',
    })
  })

  it('cannot enable detail or message queries without a conversation ID', async () => {
    const detailClient = makeQueryClient()
    renderHook(() => useConversation(undefined, { enabled: true }), {
      wrapper: makeWrapper(detailClient),
    })
    const messagesClient = makeQueryClient()
    renderHook(() => useConversationMessages(undefined, {}, { enabled: true }), {
      wrapper: makeWrapper(messagesClient),
    })

    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    expect(fetch).not.toHaveBeenCalled()
  })
})

describe('conversation mutation cache scope', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn())
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('invalidates only conversation lists after creation', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData(conversationKeys.list(), conversationPage)
    queryClient.setQueryData(conversationKeys.detail('other'), conversation)
    queryClient.setQueryData(['tasks'], ['untouched'])
    mockJson(conversation, 201)
    const { result } = renderHook(() => useCreateConversation(), {
      wrapper: makeWrapper(queryClient),
    })

    await act(async () => {
      await result.current.mutateAsync({ title: 'Agent conversation' })
    })

    expect(queryClient.getQueryState(conversationKeys.list())?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(conversationKeys.detail('other'))?.isInvalidated).toBe(
      false,
    )
    expect(queryClient.getQueryState(['tasks'])?.isInvalidated).toBe(false)
  })

  it('invalidates only the target list, detail, and messages after message submission', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData(conversationKeys.list(), conversationPage)
    queryClient.setQueryData(conversationKeys.detail(conversation.id), conversation)
    queryClient.setQueryData(conversationKeys.messageList(conversation.id), messagePage)
    queryClient.setQueryData(conversationKeys.detail('other'), conversation)
    queryClient.setQueryData(conversationKeys.messageList('other'), messagePage)
    queryClient.setQueryData(['tasks'], ['untouched'])
    mockJson(messageAccepted, 202)
    const { result } = renderHook(() => useSubmitConversationMessage(), {
      wrapper: makeWrapper(queryClient),
    })

    await act(async () => {
      await result.current.mutateAsync({
        conversationId: conversation.id,
        payload: { content: 'Hello', idempotency_key: 'message:key' },
      })
    })

    expect(queryClient.getQueryState(conversationKeys.list())?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(conversationKeys.detail(conversation.id))?.isInvalidated).toBe(
      true,
    )
    expect(
      queryClient.getQueryState(conversationKeys.messageList(conversation.id))?.isInvalidated,
    ).toBe(true)
    expect(queryClient.getQueryState(conversationKeys.detail('other'))?.isInvalidated).toBe(false)
    expect(queryClient.getQueryState(conversationKeys.messageList('other'))?.isInvalidated).toBe(
      false,
    )
    expect(queryClient.getQueryState(['tasks'])?.isInvalidated).toBe(false)
  })

  it('invalidates only target detail and messages after an approval decision', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData(conversationKeys.list(), conversationPage)
    queryClient.setQueryData(conversationKeys.detail(conversation.id), conversation)
    queryClient.setQueryData(conversationKeys.messageList(conversation.id), messagePage)
    queryClient.setQueryData(conversationKeys.detail('other'), conversation)
    mockJson(approvalDecision)
    const { result } = renderHook(() => useDecideConversationApproval(), {
      wrapper: makeWrapper(queryClient),
    })

    await act(async () => {
      await result.current.mutateAsync({
        conversationId: conversation.id,
        approvalId: approvalDecision.approval_id,
        payload: { decision: 'approve', idempotency_key: 'approval:key' },
      })
    })

    expect(queryClient.getQueryState(conversationKeys.list())?.isInvalidated).toBe(false)
    expect(queryClient.getQueryState(conversationKeys.detail(conversation.id))?.isInvalidated).toBe(
      true,
    )
    expect(
      queryClient.getQueryState(conversationKeys.messageList(conversation.id))?.isInvalidated,
    ).toBe(true)
    expect(queryClient.getQueryState(conversationKeys.detail('other'))?.isInvalidated).toBe(false)
  })

  it('removes only target detail and messages after a 204 archive', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData(conversationKeys.list(), conversationPage)
    queryClient.setQueryData(conversationKeys.detail(conversation.id), conversation)
    queryClient.setQueryData(conversationKeys.messageList(conversation.id), messagePage)
    queryClient.setQueryData(conversationKeys.detail('other'), conversation)
    queryClient.setQueryData(conversationKeys.messageList('other'), messagePage)
    queryClient.setQueryData(['tasks'], ['untouched'])
    vi.mocked(fetch).mockResolvedValueOnce(new Response(null, { status: 204 }))
    const { result } = renderHook(() => useArchiveConversation(), {
      wrapper: makeWrapper(queryClient),
    })

    await act(async () => {
      await result.current.mutateAsync(conversation.id)
    })

    expect(queryClient.getQueryState(conversationKeys.list())?.isInvalidated).toBe(true)
    expect(queryClient.getQueryData(conversationKeys.detail(conversation.id))).toBeUndefined()
    expect(queryClient.getQueryData(conversationKeys.messageList(conversation.id))).toBeUndefined()
    expect(queryClient.getQueryData(conversationKeys.detail('other'))).toEqual(conversation)
    expect(queryClient.getQueryData(conversationKeys.messageList('other'))).toEqual(messagePage)
    expect(queryClient.getQueryData(['tasks'])).toEqual(['untouched'])
  })

  it('preserves cached conversation data when archive does not return 204', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData(conversationKeys.detail(conversation.id), conversation)
    queryClient.setQueryData(conversationKeys.messageList(conversation.id), messagePage)
    vi.mocked(fetch).mockResolvedValueOnce(
      Response.json(
        {
          error: 'TURN_ALREADY_RUNNING',
          detail: 'The conversation action conflicts with persisted state',
          resolution: 'Wait for the active turn or resolve its user action',
          retryable: false,
        },
        { status: 409 },
      ),
    )
    const { result } = renderHook(() => useArchiveConversation(), {
      wrapper: makeWrapper(queryClient),
    })

    await expect(result.current.mutateAsync(conversation.id)).rejects.toMatchObject({
      errorCode: 'TURN_ALREADY_RUNNING',
    })

    expect(queryClient.getQueryData(conversationKeys.detail(conversation.id))).toEqual(conversation)
    expect(queryClient.getQueryData(conversationKeys.messageList(conversation.id))).toEqual(
      messagePage,
    )
  })

  it('preserves cached conversation data after a successful non-204 archive response', async () => {
    const queryClient = makeQueryClient()
    queryClient.setQueryData(conversationKeys.detail(conversation.id), conversation)
    queryClient.setQueryData(conversationKeys.messageList(conversation.id), messagePage)
    mockJson({ archived: true })
    const { result } = renderHook(() => useArchiveConversation(), {
      wrapper: makeWrapper(queryClient),
    })

    await expect(result.current.mutateAsync(conversation.id)).rejects.toMatchObject({
      errorCode: 'unexpected_status',
    })

    expect(queryClient.getQueryData(conversationKeys.detail(conversation.id))).toEqual(conversation)
    expect(queryClient.getQueryData(conversationKeys.messageList(conversation.id))).toEqual(
      messagePage,
    )
  })
})
