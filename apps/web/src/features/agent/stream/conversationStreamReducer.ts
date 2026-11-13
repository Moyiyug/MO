import type { AgentTurnFailurePresentation, ConversationEvent } from '@/types/agent'

export type ConversationConnectionState =
  | 'idle'
  | 'connecting'
  | 'open'
  | 'reconnecting'
  | 'closed'

export interface ConversationStreamState {
  lastSeq: number
  draftByTurn: Record<string, string>
  completingMessageId?: string
  completedMessageId?: string
  /** Display-only reasoning per turn (model.status kind=reasoning), one entry per model call. */
  reasoningByTurn?: Record<string, string[]>
  toolEvents: Record<string, ConversationEvent>
  approvalEvents: Record<string, ConversationEvent>
  connection: ConversationConnectionState
  lifecycle: {
    phase: 'idle' | 'active' | 'waiting' | 'terminal' | 'failed'
    seq: number
    statusSeq: number
  }
  failure: AgentTurnFailurePresentation | null
}

export type ConversationStreamAction =
  | { type: 'event.received'; event: ConversationEvent }
  | { type: 'assistant.reconciled'; turnId: string; completedMessageId?: string }
  | {
      type: 'connection.changed'
      connection: ConversationConnectionState
    }
  | { type: 'stream.reset' }

export const initialConversationStreamState: ConversationStreamState = {
  lastSeq: 0,
  draftByTurn: {},
  reasoningByTurn: {},
  toolEvents: {},
  approvalEvents: {},
  connection: 'idle',
  lifecycle: { phase: 'idle', seq: 0, statusSeq: 0 },
  failure: null,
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

  const lifecyclePhase = (() => {
    if (event.event_type === 'assistant.delta') return 'active' as const
    if (event.event_type === 'message.accepted') return 'active' as const
    if (event.event_type === 'waiting_user') return 'waiting' as const
    if (event.event_type === 'assistant.completed') return 'terminal' as const
    if (event.event_type === 'turn.failed') return 'failed' as const
    if (event.event_type !== 'turn.status') return null
    const status = payloadString(event, 'status')
    if (status === 'accepted' || status === 'running') return 'active' as const
    if (status === 'waiting_user') return 'waiting' as const
    if (status === 'completed') return 'terminal' as const
    if (status === 'failed') return 'failed' as const
    return null
  })()

  if (lifecyclePhase) {
    next = {
      ...next,
      completingMessageId: event.event_type === 'assistant.completed'
        ? payloadString(event, 'message_id')
        : lifecyclePhase === 'terminal' ? state.completingMessageId : undefined,
      completedMessageId: lifecyclePhase === 'terminal' ? state.completedMessageId : undefined,
      lifecycle: {
        phase: lifecyclePhase,
        seq: event.seq,
        statusSeq:
          event.event_type === 'assistant.delta'
            ? state.lifecycle.statusSeq
            : event.seq,
      },
    }
  }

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

  if (event.event_type === 'model.status' && event.payload.kind === 'reasoning') {
    const turnId = payloadString(event, 'turn_id')
    const text = payloadString(event, 'text')
    if (turnId && text) {
      next = {
        ...next,
        reasoningByTurn: {
          ...state.reasoningByTurn,
          [turnId]: [...(state.reasoningByTurn?.[turnId] ?? []), text],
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

  if (event.event_type === 'turn.failed') {
    const turnId = payloadString(event, 'turn_id')
    const errorCode = payloadString(event, 'error_code')
    const message = payloadString(event, 'message')
    const resolution = payloadString(event, 'resolution')
    if (turnId && errorCode && message && resolution) {
      next = {
        ...next,
        failure: {
          turn_id: turnId,
          error_code: errorCode,
          message,
          resolution,
          retryable: event.payload.retryable === true,
        },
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
      return {
        ...state,
        draftByTurn,
        completedMessageId: action.completedMessageId && action.completedMessageId === state.completingMessageId
          ? action.completedMessageId
          : state.completedMessageId,
      }
    }
    case 'connection.changed':
      return state.connection === action.connection
        ? state
        : { ...state, connection: action.connection }
    case 'stream.reset':
      return { ...initialConversationStreamState }
  }
}
