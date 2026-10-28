import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import type { ConversationMessage } from '@/types/agent'

import { conversationStreamReducer, initialConversationStreamState } from '../stream/conversationStreamReducer'
import { MessageTimeline } from './MessageTimeline'

const base = {
  conversation_id: 'c1', tool_call_id: null, task_id: null, evidence_ids: [],
  idempotency_key: null, input_fingerprint: null, created_at: '2026-10-28T00:00:00Z',
}
const user: ConversationMessage = { ...base, id: 'u', seq: 1, role: 'user', content: '问题', turn_id: 't1' }
const tool: ConversationMessage = { ...base, id: 'tool', seq: 2, role: 'tool', content: '{}', turn_id: 't1', tool_call_id: 'call-1' }
const interim: ConversationMessage = { ...base, id: 'mid', seq: 3, role: 'assistant', content: '我先查一下来源', turn_id: 't1' }
const tool2: ConversationMessage = { ...base, id: 'tool2', seq: 4, role: 'tool', content: '{}', turn_id: 't1', tool_call_id: 'call-2' }
const final: ConversationMessage = {
  ...base, id: 'final', seq: 5, role: 'assistant', content: '最终回答', turn_id: 't1',
  meta: { reasoning: ['先比较两种方法的假设'] },
}

function renderTimeline(props: Partial<Parameters<typeof MessageTimeline>[0]>) {
  return render(<MemoryRouter><MessageTimeline messages={[]} {...props} /></MemoryRouter>)
}

describe('folded thinking/process block', () => {
  it('shows only the final answer by default and folds reasoning, tools and interim notes', async () => {
    renderTimeline({ messages: [user, tool, interim, tool2, final] })
    expect(screen.getByText('最终回答')).toBeInTheDocument()
    expect(screen.queryByText('我先查一下来源')).not.toBeInTheDocument()
    expect(screen.queryByText('先比较两种方法的假设')).not.toBeInTheDocument()
    const summary = screen.getByRole('button', { name: /已思考 · 调用 2 项能力/ })
    expect(summary).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(summary)
    expect(screen.getByText('先比较两种方法的假设')).toBeInTheDocument()
    expect(screen.getByText('我先查一下来源')).toBeInTheDocument()
  })

  it('stays open while the turn runs and collapses once the answer starts', () => {
    const { rerender } = renderTimeline({
      messages: [user, tool], activeTurnId: 't1', reasoningByTurn: { t1: ['正在想'] },
    })
    expect(screen.getByRole('button', { name: /正在/ })).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('正在想')).toBeInTheDocument()
    rerender(<MemoryRouter><MessageTimeline messages={[user, tool]} activeTurnId="t1" reasoningByTurn={{ t1: ['正在想'] }} draftByTurn={{ t1: '答案开头' }} /></MemoryRouter>)
    expect(screen.getByText('答案开头')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /已思考/ })).toHaveAttribute('aria-expanded', 'false')
  })

  it('collects reasoning events from the stream', () => {
    const state = conversationStreamReducer(initialConversationStreamState, {
      type: 'event.received',
      event: { id: 'e', conversation_id: 'c1', seq: 1, event_type: 'model.status', created_at: '', payload: { kind: 'reasoning', turn_id: 't1', text: 'abc' } },
    })
    expect(state.reasoningByTurn?.t1).toEqual(['abc'])
  })
})
