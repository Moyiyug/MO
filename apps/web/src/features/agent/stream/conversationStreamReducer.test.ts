import { describe, expect, it } from 'vitest'

import type { ConversationEvent } from '@/types/agent'

import {
  conversationStreamReducer,
  initialConversationStreamState,
} from './conversationStreamReducer'

function event(
  seq: number,
  eventType: ConversationEvent['event_type'],
  payload: Record<string, unknown>,
): ConversationEvent {
  return {
    id: `event-${seq}`,
    conversation_id: 'conversation-1',
    seq,
    event_type: eventType,
    payload,
    created_at: '2026-07-13T00:00:00Z',
  }
}

describe('conversationStreamReducer', () => {
  it('advances lastSeq monotonically and ignores duplicate or older events', () => {
    const first = conversationStreamReducer(initialConversationStreamState, {
      type: 'event.received',
      event: event(3, 'assistant.delta', {
        turn_id: 'turn-1',
        delta: 'first',
      }),
    })
    const duplicate = conversationStreamReducer(first, {
      type: 'event.received',
      event: event(3, 'assistant.delta', {
        turn_id: 'turn-1',
        delta: 'duplicate',
      }),
    })
    const older = conversationStreamReducer(duplicate, {
      type: 'event.received',
      event: event(2, 'assistant.delta', {
        turn_id: 'turn-1',
        delta: 'older',
      }),
    })

    expect(first.lastSeq).toBe(3)
    expect(first.draftByTurn['turn-1']).toBe('first')
    expect(duplicate).toBe(first)
    expect(older).toBe(first)
  })

  it('accumulates assistant deltas by turn', () => {
    const first = conversationStreamReducer(initialConversationStreamState, {
      type: 'event.received',
      event: event(1, 'assistant.delta', {
        turn_id: 'turn-1',
        delta: 'Research ',
      }),
    })
    const second = conversationStreamReducer(first, {
      type: 'event.received',
      event: event(2, 'assistant.delta', {
        turn_id: 'turn-1',
        delta: 'complete',
      }),
    })

    expect(second.draftByTurn).toEqual({ 'turn-1': 'Research complete' })
    expect(second.lifecycle).toEqual({ phase: 'active', seq: 2, statusSeq: 0 })
  })

  it.each([
    ['waiting_user', {}, 'waiting'],
    ['assistant.completed', { message_id: 'message-1' }, 'terminal'],
    ['turn.failed', {}, 'failed'],
  ] as const)('projects %s into a status-relevant lifecycle', (eventType, payload, phase) => {
    const projected = conversationStreamReducer(initialConversationStreamState, {
      type: 'event.received', event: event(7, eventType, payload),
    })

    expect(projected.lifecycle).toEqual({ phase, seq: 7, statusSeq: 7 })
  })

  it('accepts only known turn.status payloads and keeps unknown status data inert', () => {
    const active = conversationStreamReducer(initialConversationStreamState, {
      type: 'event.received', event: event(2, 'turn.status', { status: 'running' }),
    })
    const unknown = conversationStreamReducer(active, {
      type: 'event.received', event: event(3, 'turn.status', { status: 'made_up' }),
    })

    expect(active.lifecycle).toEqual({ phase: 'active', seq: 2, statusSeq: 2 })
    expect(unknown.lifecycle).toEqual(active.lifecycle)
    expect(unknown.lastSeq).toBe(3)
  })

  it('retains only the typed safe turn failure envelope and defaults retryable to false', () => {
    const projected = conversationStreamReducer(initialConversationStreamState, {
      type: 'event.received',
      event: event(7, 'turn.failed', {
        turn_id: 'turn-7', error_code: 'AMBIGUOUS_RECOVERY',
        message: '无法确认中断前的 Agent 轮次是否完整结束。',
        resolution: '请刷新会话并核对审计记录；确认状态后再决定下一步。',
        retryable: false,
        stack: 'must-not-project',
      }),
    })

    expect(projected.failure).toEqual({
      turn_id: 'turn-7', error_code: 'AMBIGUOUS_RECOVERY',
      message: '无法确认中断前的 Agent 轮次是否完整结束。',
      resolution: '请刷新会话并核对审计记录；确认状态后再决定下一步。',
      retryable: false,
    })
    expect(projected.failure).not.toHaveProperty('stack')
  })

  it('keeps a completed assistant draft until persisted messages reconcile', () => {
    const streaming = conversationStreamReducer(initialConversationStreamState, {
      type: 'event.received',
      event: event(1, 'assistant.delta', {
        turn_id: 'turn-1',
        delta: 'Persist me',
      }),
    })
    const completed = conversationStreamReducer(streaming, {
      type: 'event.received',
      event: event(2, 'assistant.completed', {
        turn_id: 'turn-1',
        message_id: 'message-1',
      }),
    })

    expect(completed.lastSeq).toBe(2)
    expect(completed.draftByTurn['turn-1']).toBe('Persist me')
    expect(completed.completedMessageId).toBeUndefined()

    const reconciled = conversationStreamReducer(completed, {
      type: 'assistant.reconciled',
      turnId: 'turn-1',
      completedMessageId: 'message-1',
    })
    expect(reconciled.draftByTurn).toEqual({})
    expect(reconciled.completedMessageId).toBe('message-1')

    const failed = conversationStreamReducer(completed, {
      type: 'event.received',
      event: event(3, 'turn.failed', { turn_id: 'turn-1' }),
    })
    const reconciledAfterFailure = conversationStreamReducer(failed, {
      type: 'assistant.reconciled',
      turnId: 'turn-1',
      completedMessageId: 'message-1',
    })
    expect(reconciledAfterFailure.draftByTurn).toEqual({})
    expect(reconciledAfterFailure.completedMessageId).toBeUndefined()
  })

  it('projects the latest tool event by tool call', () => {
    const proposed = conversationStreamReducer(initialConversationStreamState, {
      type: 'event.received',
      event: event(1, 'tool.proposed', {
        tool_call_id: 'call-1',
        status: 'proposed',
      }),
    })
    const completedEvent = event(2, 'tool.completed', {
      tool_call_id: 'call-1',
      status: 'completed',
    })
    const completed = conversationStreamReducer(proposed, {
      type: 'event.received',
      event: completedEvent,
    })

    expect(completed.toolEvents).toEqual({ 'call-1': completedEvent })
  })

  it('projects waiting_user and later approval events by approval', () => {
    const waitingEvent = event(1, 'waiting_user', {
      approval_id: 'approval-1',
      reason: 'Approval required',
      required_action: 'Approve or reject',
    })
    const waiting = conversationStreamReducer(initialConversationStreamState, {
      type: 'event.received',
      event: waitingEvent,
    })

    expect(waiting.approvalEvents).toEqual({ 'approval-1': waitingEvent })
  })

  it('represents reconnecting without introducing a failed connection state', () => {
    const connecting = conversationStreamReducer(initialConversationStreamState, {
      type: 'connection.changed',
      connection: 'connecting',
    })
    const reconnecting = conversationStreamReducer(connecting, {
      type: 'connection.changed',
      connection: 'reconnecting',
    })

    expect(reconnecting.connection).toBe('reconnecting')
  })
})
