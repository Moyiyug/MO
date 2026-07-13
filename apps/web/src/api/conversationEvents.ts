import { getApiBaseUrl } from '@/api/client'
import {
  CONVERSATION_EVENT_TYPES,
  type ConversationEvent,
} from '@/types/agent'

export interface ConversationEventCallbacks {
  onEvent: (event: ConversationEvent) => void
  onOpen?: () => void
  onError?: (error?: unknown) => void
}

export interface ConversationEventSubscription {
  close: () => void
}

export function subscribeConversationEvents(
  conversationId: string,
  since: number,
  callbacks: ConversationEventCallbacks,
): ConversationEventSubscription {
  const base = getApiBaseUrl()
  const url = `${base}/api/conversations/${encodeURIComponent(conversationId)}/events?since=${since}`
  const source = new EventSource(url)
  let closed = false

  const close = () => {
    if (closed) return
    closed = true
    source.close()
  }

  source.onopen = () => {
    if (!closed) callbacks.onOpen?.()
  }

  for (const eventType of CONVERSATION_EVENT_TYPES) {
    source.addEventListener(eventType, (message) => {
      if (closed) return
      try {
        callbacks.onEvent(JSON.parse(message.data) as ConversationEvent)
      } catch (error) {
        close()
        callbacks.onError?.(error)
      }
    })
  }

  source.onerror = () => {
    if (closed) return
    close()
    callbacks.onError?.()
  }

  return { close }
}
