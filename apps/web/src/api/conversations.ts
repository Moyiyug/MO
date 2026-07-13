import {
  useMutation,
  useQuery,
  useQueryClient,
  type UseQueryOptions,
} from '@tanstack/react-query'

import {
  CONVERSATION_LIST_QUERY_CONSTRAINTS,
  MESSAGE_LIST_QUERY_CONSTRAINTS,
  type ApprovalDecisionRequest,
  type ApprovalDecisionResponse,
  type Conversation,
  type ConversationCreateRequest,
  type ConversationListQuery,
  type ConversationPage,
  type MessageAcceptedResponse,
  type MessageCreateRequest,
  type MessageListQuery,
  type MessagePage,
} from '@/types/agent'

import { api } from './client'

function conversationListQuery(query: ConversationListQuery = {}) {
  return {
    limit: query.limit ?? CONVERSATION_LIST_QUERY_CONSTRAINTS.limit.default,
    cursor: query.cursor ?? null,
  }
}

function messageListQuery(query: MessageListQuery = {}) {
  return {
    limit: query.limit ?? MESSAGE_LIST_QUERY_CONSTRAINTS.limit.default,
    cursor: query.cursor ?? null,
  }
}

function toSearchParams(query: { limit: number; cursor: number | null }): string {
  const params = new URLSearchParams({ limit: String(query.limit) })
  if (query.cursor !== null) {
    params.set('cursor', String(query.cursor))
  }
  return params.toString()
}

function conversationPath(conversationId: string): string {
  return `/api/conversations/${encodeURIComponent(conversationId)}`
}

export const conversationKeys = {
  all: ['conversations'] as const,
  lists: ['conversations', 'list'] as const,
  list: (query: ConversationListQuery = {}) =>
    ['conversations', 'list', conversationListQuery(query)] as const,
  details: ['conversations', 'detail'] as const,
  detail: (conversationId: string) =>
    ['conversations', 'detail', conversationId] as const,
  messages: (conversationId: string) =>
    ['conversations', 'detail', conversationId, 'messages'] as const,
  messageList: (conversationId: string, query: MessageListQuery = {}) =>
    [
      'conversations',
      'detail',
      conversationId,
      'messages',
      messageListQuery(query),
    ] as const,
}

export function fetchConversations(
  query: ConversationListQuery = {},
): Promise<ConversationPage> {
  return api<ConversationPage>(
    `/api/conversations?${toSearchParams(conversationListQuery(query))}`,
  )
}

export function fetchConversation(conversationId: string): Promise<Conversation> {
  return api<Conversation>(conversationPath(conversationId))
}

export function fetchConversationMessages(
  conversationId: string,
  query: MessageListQuery = {},
): Promise<MessagePage> {
  return api<MessagePage>(
    `${conversationPath(conversationId)}/messages?${toSearchParams(messageListQuery(query))}`,
  )
}

export function createConversation(
  payload: ConversationCreateRequest,
): Promise<Conversation> {
  return api<Conversation>('/api/conversations', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function archiveConversation(conversationId: string): Promise<void> {
  return api<void>(conversationPath(conversationId), { method: 'DELETE' }, 204)
}

export function submitConversationMessage(
  conversationId: string,
  payload: MessageCreateRequest,
): Promise<MessageAcceptedResponse> {
  return api<MessageAcceptedResponse>(`${conversationPath(conversationId)}/messages`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export function decideConversationApproval(
  conversationId: string,
  approvalId: string,
  payload: ApprovalDecisionRequest,
): Promise<ApprovalDecisionResponse> {
  return api<ApprovalDecisionResponse>(
    `${conversationPath(conversationId)}/approvals/${encodeURIComponent(approvalId)}`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
  )
}

export function useConversations(
  query: ConversationListQuery = {},
  options?: Omit<UseQueryOptions<ConversationPage>, 'queryKey' | 'queryFn'>,
) {
  return useQuery({
    queryKey: conversationKeys.list(query),
    queryFn: () => fetchConversations(query),
    ...options,
  })
}

export function useConversation(
  conversationId: string | undefined,
  options?: Omit<UseQueryOptions<Conversation>, 'queryKey' | 'queryFn'>,
) {
  const enabled = conversationId ? options?.enabled : false
  return useQuery({
    ...options,
    queryKey: conversationKeys.detail(conversationId ?? ''),
    queryFn: () => fetchConversation(conversationId!),
    enabled,
  })
}

export function useConversationMessages(
  conversationId: string | undefined,
  query: MessageListQuery = {},
  options?: Omit<UseQueryOptions<MessagePage>, 'queryKey' | 'queryFn'>,
) {
  const enabled = conversationId ? options?.enabled : false
  return useQuery({
    ...options,
    queryKey: conversationKeys.messageList(conversationId ?? '', query),
    queryFn: () => fetchConversationMessages(conversationId!, query),
    enabled,
  })
}

export function useCreateConversation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: createConversation,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: conversationKeys.lists })
    },
  })
}

export function useArchiveConversation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: archiveConversation,
    onSuccess: (_data, conversationId) => {
      void queryClient.invalidateQueries({ queryKey: conversationKeys.lists })
      queryClient.removeQueries({
        queryKey: conversationKeys.detail(conversationId),
        exact: true,
      })
      queryClient.removeQueries({ queryKey: conversationKeys.messages(conversationId) })
    },
  })
}

export function useSubmitConversationMessage() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      conversationId,
      payload,
    }: {
      conversationId: string
      payload: MessageCreateRequest
    }) => submitConversationMessage(conversationId, payload),
    onSuccess: (_data, { conversationId }) => {
      void queryClient.invalidateQueries({ queryKey: conversationKeys.lists })
      void queryClient.invalidateQueries({
        queryKey: conversationKeys.detail(conversationId),
        exact: true,
      })
      void queryClient.invalidateQueries({
        queryKey: conversationKeys.messages(conversationId),
      })
    },
  })
}

export function useDecideConversationApproval() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      conversationId,
      approvalId,
      payload,
    }: {
      conversationId: string
      approvalId: string
      payload: ApprovalDecisionRequest
    }) => decideConversationApproval(conversationId, approvalId, payload),
    onSuccess: (_data, { conversationId }) => {
      void queryClient.invalidateQueries({
        queryKey: conversationKeys.detail(conversationId),
        exact: true,
      })
      void queryClient.invalidateQueries({
        queryKey: conversationKeys.messages(conversationId),
      })
    },
  })
}
