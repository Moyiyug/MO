import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useReducer, useRef } from 'react'

import {
  subscribeConversationEvents,
  type ConversationEventSubscription,
} from '@/api/conversationEvents'
import { conversationKeys } from '@/api/conversations'
import type { ConversationEvent, MessagePage } from '@/types/agent'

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
      const messages = queryClient
        .getQueriesData<MessagePage>({
          queryKey: conversationKeys.messages(conversationId),
        })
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
            lastSeqRef.current = Math.max(lastSeqRef.current, event.seq)
            dispatch({ type: 'event.received', event })

            if (event.event_type === 'assistant.completed') {
              const messageId = completedMessageId(event)
              if (!messageId) return
              pendingCompletedMessageIds.add(messageId)
              void queryClient
                .invalidateQueries({
                  queryKey: conversationKeys.messages(conversationId),
                })
                .then(reconcilePersistedDrafts)
                .catch(() => undefined)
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
