import { useQueryClient, type InfiniteData, type QueryClient } from '@tanstack/react-query'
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
  type Conversation,
  type ConversationEvent,
  type MessagePage,
} from '@/types/agent'

import {
  conversationStreamReducer,
  initialConversationStreamState,
  type ConversationStreamState,
} from './conversationStreamReducer'

const MID_TURN_REFRESH = new Set(['tool.completed', 'tool.failed', 'turn.status', 'turn.failed'])

const INITIAL_RECONNECT_DELAY_MS = 500
const MAX_RECONNECT_DELAY_MS = 8_000
export const MAX_MESSAGE_RECONCILIATION_PAGES = 50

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

function completedMessageOffset(event: ConversationEvent): number | null {
  const value = event.payload.message_seq
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 1) return null
  const pageSize = MESSAGE_LIST_QUERY_CONSTRAINTS.limit.max
  return Math.floor((value - 1) / pageSize) * pageSize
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
  return queryClient.getQueriesData<MessagePage | InfiniteData<MessagePage>>({
    queryKey: conversationKeys.messages(conversationId),
  }).flatMap(([, data]) => {
    if (!data) return []
    return 'pages' in data ? data.pages : [data]
  })
}

function mergeIntoTimelineCaches(
  queryClient: QueryClient,
  conversationId: string,
  message: MessagePage['items'][number],
) {
  for (const [key, data] of queryClient.getQueriesData<InfiniteData<MessagePage>>({
    queryKey: conversationKeys.messages(conversationId),
  })) {
    if (!data || !('pages' in data) || data.pages.length === 0) continue
    if (data.pages.some((page) => page.items.some((item) => item.id === message.id))) continue
    const pages = [...data.pages]
    const lastIndex = pages.length - 1
    pages[lastIndex] = {
      ...pages[lastIndex],
      items: [...pages[lastIndex].items, message].sort((left, right) => left.seq - right.seq),
    }
    queryClient.setQueryData(key, { ...data, pages })
  }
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
    let reconciliationWorker: Promise<void> | undefined
    let reconciliationWorkerStarted = false
    let reconciliationRerunRequested = false
    let reconciliationStartOffset: number | null = null

    lastSeqRef.current = 0
    dispatch({ type: 'stream.reset' })
    if (!conversationId) return
    // The event connection replays history from zero. The detail snapshot marks replies
    // already persisted before this view opened, even when only the tail page is loaded.
    const detailKey = conversationKeys.detail(conversationId)
    let openingMessageSeq: number | undefined
    const establishOpeningWatermark = () => {
      if (openingMessageSeq !== undefined) return
      const detail = queryClient.getQueryState<Conversation>(detailKey)
      // The route revalidates on mount even when it can render from cache.
      if (detail?.status === 'success' && detail.fetchStatus === 'idle') {
        openingMessageSeq = detail.data?.last_message_seq
      }
    }

    const reconcilePersistedDrafts = () => {
      if (disposed || pendingCompletedMessageIds.size === 0) return
      const messages = cachedMessagePages(queryClient, conversationId)
        .flatMap((page) => page.items)

      for (const messageId of pendingCompletedMessageIds) {
        const message = messages.find(
          (candidate) =>
            candidate.id === messageId && candidate.role === 'assistant',
        )
        if (!message?.turn_id) continue
        mergeIntoTimelineCaches(queryClient, conversationId, message)
        pendingCompletedMessageIds.delete(messageId)
        dispatch({
          type: 'assistant.reconciled',
          turnId: message.turn_id,
          completedMessageId: openingMessageSeq !== undefined && message.seq > openingMessageSeq ? message.id : undefined,
        })
      }
      if (pendingCompletedMessageIds.size === 0) reconciliationStartOffset = null
    }

    const scanPersistedCompletions = async (
      invalidation: Promise<void>,
    ) => {
      await invalidation
      if (disposed) return
      reconcilePersistedDrafts()
      if (pendingCompletedMessageIds.size === 0) return

      let cursor: number | null = reconciliationStartOffset
      const visitedOffsets = new Set<number>()
      for (
        let pageIndex = 0;
        pageIndex < MAX_MESSAGE_RECONCILIATION_PAGES &&
        !disposed &&
        pendingCompletedMessageIds.size > 0;
        pageIndex += 1
      ) {
        const offset = cursor ?? 0
        if (visitedOffsets.has(offset)) return
        visitedOffsets.add(offset)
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
        if (pendingCompletedMessageIds.size === 0) return
        const followingCursor = nextCursor(page.next_cursor)
        if (
          followingCursor === null ||
          followingCursor <= offset ||
          visitedOffsets.has(followingCursor)
        ) {
          return
        }
        cursor = followingCursor
      }
    }

    const scheduleReconciliation = () => {
      if (disposed) return
      if (reconciliationWorker) {
        if (reconciliationWorkerStarted) reconciliationRerunRequested = true
        return
      }

      reconciliationWorkerStarted = false
      reconciliationRerunRequested = false
      const invalidation = queryClient.invalidateQueries({
        queryKey: conversationKeys.messages(conversationId),
      })
      const worker = Promise.resolve().then(async () => {
        if (disposed) return
        reconciliationWorkerStarted = true
        await scanPersistedCompletions(invalidation)
      })
      reconciliationWorker = worker
      void worker.catch(() => undefined).then(() => {
        if (reconciliationWorker !== worker) return
        reconciliationWorker = undefined
        reconciliationWorkerStarted = false
        if (disposed) return
        const shouldRerun = reconciliationRerunRequested
        reconciliationRerunRequested = false
        if (shouldRerun) scheduleReconciliation()
      })
    }
    const unsubscribeQueryCache = queryClient
      .getQueryCache()
      .subscribe((event) => {
        if (event.type === 'updated' && event.action.type === 'success'
          && event.query.queryKey.length === detailKey.length
          && detailKey.every((part, index) => part === event.query.queryKey[index])) {
          establishOpeningWatermark()
        }
        reconcilePersistedDrafts()
      })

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
            establishOpeningWatermark()
            reconnectAttempt = 0
            dispatch({ type: 'connection.changed', connection: 'open' })
          },
          onEvent: (event) => {
            if (disposed) return
            if (event.seq <= lastSeqRef.current) return
            establishOpeningWatermark()
            lastSeqRef.current = event.seq
            dispatch({ type: 'event.received', event })

            // Interim answers and tool audit rows are persisted mid-turn (e.g. before an
            // approval card): pull them in instead of waiting for the final answer.
            if (MID_TURN_REFRESH.has(event.event_type)) {
              void queryClient.invalidateQueries({ queryKey: conversationKeys.messages(conversationId) })
            }

            if (event.event_type === 'assistant.completed') {
              const messageId = completedMessageId(event)
              if (!messageId) return
              pendingCompletedMessageIds.add(messageId)
              const offset = completedMessageOffset(event)
              if (offset !== null) {
                reconciliationStartOffset = reconciliationStartOffset === null
                  ? offset
                  : Math.min(reconciliationStartOffset, offset)
              }
              scheduleReconciliation()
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
