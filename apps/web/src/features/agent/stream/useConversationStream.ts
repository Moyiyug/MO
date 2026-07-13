import { useQueryClient, type QueryClient, type QueryKey } from '@tanstack/react-query'
import { useEffect, useReducer, useRef } from 'react'

import {
  subscribeConversationEvents,
  type ConversationEventSubscription,
} from '@/api/conversationEvents'
import {
  conversationKeys,
  fetchConversationMessages,
} from '@/api/conversations'
import {
  MESSAGE_LIST_QUERY_CONSTRAINTS,
  type ConversationEvent,
  type MessagePage,
} from '@/types/agent'

import {
  conversationStreamReducer,
  initialConversationStreamState,
  type ConversationStreamState,
} from './conversationStreamReducer'

const INITIAL_RECONNECT_DELAY_MS = 500
const MAX_RECONNECT_DELAY_MS = 8_000

function reconnectDelay(attempt: number): number {
  return Math.min(
    INITIAL_RECONNECT_DELAY_MS * 2 ** attempt,
    MAX_RECONNECT_DELAY_MS,
  )
}

function completedMessageId(event: ConversationEvent): string | undefined {
  const messageId = event.payload.message_id
  return typeof messageId === 'string' && messageId.length > 0
    ? messageId
    : undefined
}

function queryCursor(queryKey: QueryKey): number | null {
  const query = queryKey.at(-1)
  if (typeof query !== 'object' || query === null || !('cursor' in query)) {
    return null
  }
  const cursor = query.cursor
  return typeof cursor === 'number' && Number.isInteger(cursor) && cursor >= 0
    ? cursor
    : null
}

function nextCursor(value: string | null): number | null {
  if (value === null || !/^\d+$/.test(value)) return null
  const cursor = Number(value)
  return Number.isSafeInteger(cursor) ? cursor : null
}

function cachedMessagePages(
  queryClient: QueryClient,
  conversationId: string,
) {
  return queryClient.getQueriesData<MessagePage>({
    queryKey: conversationKeys.messages(conversationId),
  })
}

function highestKnownCursor(
  pages: Array<[QueryKey, MessagePage | undefined]>,
): number | null {
  let highest: number | null = null
  for (const [queryKey, page] of pages) {
    if (!page || page.items.length === 0) continue
    const cursor = queryCursor(queryKey) ?? 0
    const pageEnd = nextCursor(page.next_cursor) ?? cursor + page.items.length
    highest = highest === null ? pageEnd : Math.max(highest, pageEnd)
  }
  return highest
}

export function useConversationStream(
  conversationId: string | undefined,
): ConversationStreamState {
  const queryClient = useQueryClient()
  const [state, dispatch] = useReducer(
    conversationStreamReducer,
    initialConversationStreamState,
  )
  const lastSeqRef = useRef(0)

  useEffect(() => {
    let disposed = false
    let reconnectAttempt = 0
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined
    let subscription: ConversationEventSubscription | undefined
    const pendingCompletedMessageIds = new Set<string>()

    lastSeqRef.current = 0
    dispatch({ type: 'stream.reset' })
    if (!conversationId) return

    const reconcilePersistedDrafts = () => {
      if (disposed || pendingCompletedMessageIds.size === 0) return
      const messages = cachedMessagePages(queryClient, conversationId)
        .flatMap(([, page]) => page?.items ?? [])

      for (const messageId of pendingCompletedMessageIds) {
        const message = messages.find(
          (candidate) =>
            candidate.id === messageId && candidate.role === 'assistant',
        )
        if (!message?.turn_id) continue
        pendingCompletedMessageIds.delete(messageId)
        dispatch({ type: 'assistant.reconciled', turnId: message.turn_id })
      }
    }

    const fetchPersistedCompletion = async (messageId: string) => {
      await queryClient.invalidateQueries({
        queryKey: conversationKeys.messages(conversationId),
      })
      if (disposed) return
      reconcilePersistedDrafts()
      if (!pendingCompletedMessageIds.has(messageId)) return

      let cursor = highestKnownCursor(
        cachedMessagePages(queryClient, conversationId),
      )
      const visitedCursors = new Set<number | null>()
      while (!disposed && pendingCompletedMessageIds.has(messageId)) {
        if (visitedCursors.has(cursor)) return
        visitedCursors.add(cursor)
        const query = {
          limit: MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max,
          cursor,
        }
        const page = await fetchConversationMessages(conversationId, query)
        if (disposed) return
        queryClient.setQueryData(
          conversationKeys.messageList(conversationId, query),
          page,
        )
        reconcilePersistedDrafts()
        if (!pendingCompletedMessageIds.has(messageId)) return
        const followingCursor = nextCursor(page.next_cursor)
        if (followingCursor === null) return
        cursor = followingCursor
      }
    }
    const unsubscribeQueryCache = queryClient
      .getQueryCache()
      .subscribe(reconcilePersistedDrafts)

    const clearReconnectTimer = () => {
      if (reconnectTimer !== undefined) {
        clearTimeout(reconnectTimer)
        reconnectTimer = undefined
      }
    }

    const connect = () => {
      if (disposed) return
      clearReconnectTimer()
      subscription?.close()
      subscription = subscribeConversationEvents(
        conversationId,
        lastSeqRef.current,
        {
          onOpen: () => {
            if (disposed) return
            reconnectAttempt = 0
            dispatch({ type: 'connection.changed', connection: 'open' })
          },
          onEvent: (event) => {
            if (disposed) return
            if (event.seq <= lastSeqRef.current) return
            lastSeqRef.current = event.seq
            dispatch({ type: 'event.received', event })

            if (event.event_type === 'assistant.completed') {
              const messageId = completedMessageId(event)
              if (!messageId) return
              pendingCompletedMessageIds.add(messageId)
              void fetchPersistedCompletion(messageId).catch(() => undefined)
            }
          },
          onError: () => {
            if (disposed || reconnectTimer !== undefined) return
            subscription?.close()
            dispatch({ type: 'connection.changed', connection: 'reconnecting' })
            const delay = reconnectDelay(reconnectAttempt)
            reconnectAttempt += 1
            reconnectTimer = setTimeout(connect, delay)
          },
        },
      )
    }

    dispatch({ type: 'connection.changed', connection: 'connecting' })
    connect()

    return () => {
      disposed = true
      unsubscribeQueryCache()
      clearReconnectTimer()
      subscription?.close()
    }
  }, [conversationId, queryClient])

  return state
}
