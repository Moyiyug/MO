import type { ConversationEvent } from '@/types/agent'

export type ConversationConnectionState =
  | 'idle'
  | 'connecting'
  | 'open'
  | 'reconnecting'
  | 'closed'

export interface ConversationStreamState {
  lastSeq: number
  draftByTurn: Record<string, string>
  toolEvents: Record<string, ConversationEvent>
  approvalEvents: Record<string, ConversationEvent>
  connection: ConversationConnectionState
}

export type ConversationStreamAction =
  | { type: 'event.received'; event: ConversationEvent }
  | { type: 'assistant.reconciled'; turnId: string }
  | {
      type: 'connection.changed'
      connection: ConversationConnectionState
    }
  | { type: 'stream.reset' }

export const initialConversationStreamState: ConversationStreamState = {
  lastSeq: 0,
  draftByTurn: {},
  toolEvents: {},
  approvalEvents: {},
  connection: 'idle',
}

function payloadString(
  event: ConversationEvent,
  ...keys: string[]
): string | undefined {
  for (const key of keys) {
    const value = event.payload[key]
    if (typeof value === 'string' && value.length > 0) return value
  }
  return undefined
}

function projectEvent(
  state: ConversationStreamState,
  event: ConversationEvent,
): ConversationStreamState {
  let next = { ...state, lastSeq: event.seq }

  if (event.event_type === 'assistant.delta') {
    const turnId = payloadString(event, 'turn_id')
    const delta = payloadString(event, 'delta', 'content')
    if (turnId && delta !== undefined) {
      next = {
        ...next,
        draftByTurn: {
          ...state.draftByTurn,
          [turnId]: `${state.draftByTurn[turnId] ?? ''}${delta}`,
        },
      }
    }
  }

  if (event.event_type.startsWith('tool.')) {
    const toolCallId = payloadString(event, 'tool_call_id', 'call_id')
    if (toolCallId) {
      next = {
        ...next,
        toolEvents: { ...state.toolEvents, [toolCallId]: event },
      }
    }
  }

  const approvalId = payloadString(event, 'approval_id')
  if (approvalId) {
    next = {
      ...next,
      approvalEvents: { ...state.approvalEvents, [approvalId]: event },
    }
  }

  return next
}

export function conversationStreamReducer(
  state: ConversationStreamState,
  action: ConversationStreamAction,
): ConversationStreamState {
  switch (action.type) {
    case 'event.received':
      if (action.event.seq <= state.lastSeq) return state
      return projectEvent(state, action.event)
    case 'assistant.reconciled': {
      if (!(action.turnId in state.draftByTurn)) return state
      const draftByTurn = { ...state.draftByTurn }
      delete draftByTurn[action.turnId]
      return { ...state, draftByTurn }
    }
    case 'connection.changed':
      return state.connection === action.connection
        ? state
        : { ...state, connection: action.connection }
    case 'stream.reset':
      return { ...initialConversationStreamState }
  }
}
