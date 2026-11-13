import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { ConversationMemoryEvents, ConversationMemoryItem } from '@/api/conversationMemory'
import type { ConversationMessage } from '@/types/agent'

import { CompactionDivider, MemoryChipRow } from './MemoryChips'
import { isCompactCommand, placeMemoryEvents } from './memoryPlacement'
import { useConversationMemoryLayer } from './useConversationMemoryLayer'

function msg(id: string, role: 'user' | 'assistant', seq: number, created_at: string, content = 'x') {
  return { id, role, seq, created_at, content } as unknown as ConversationMessage
}

function mem(over: Partial<ConversationMemoryItem>): ConversationMemoryItem {
  return {
    id: 'm1', scope: 'user', scope_id: null, kind: 'fact', content: '用户只用 CPU', source_ref: 'conversation:c1',
    status: 'active', superseded_by: null, confidence: 0.8, created_at: '2026-10-29T05:00:10', updated_at: null,
    op: 'add', replaced_id: null, replaced_content: null, ...over,
  }
}

const messages = [
  msg('u1', 'user', 1, '2026-10-29T05:00:00Z'),
  msg('a1', 'assistant', 2, '2026-10-29T05:00:05Z'),
  msg('u2', 'user', 3, '2026-10-29T05:01:00Z'),
  msg('a2', 'assistant', 4, '2026-10-29T05:01:05Z'),
]

describe('placeMemoryEvents', () => {
  it('anchors chips after the last reply before the write and dividers before the cut', () => {
    const events: ConversationMemoryEvents = {
      compactions: [{ cut_message_id: 'u2', summary: '## 目标\nA', manual: true, at: 1 }],
      memories: [
        mem({ id: 'm1', created_at: '2026-10-29T05:00:10' }),
        mem({ id: 'm2', created_at: '2026-10-29T05:01:30', status: 'proposed', op: 'propose' }),
        mem({ id: 'm3', created_at: '2026-10-29T05:01:30', status: 'superseded' }),
        mem({ id: 'm4', created_at: '2026-10-29T04:00:00' }),
      ],
    }
    const p = placeMemoryEvents(messages, events)
    expect(p.dividers.u2.manual).toBe(true)
    expect(p.chips.a1.map((i) => i.id)).toEqual(['m1', 'm4'].filter((id) => id === 'm1'))
    expect(p.chips.a2.map((i) => i.id)).toEqual(['m2', 'm4'])
    expect(Object.values(p.chips).flat().some((i) => i.id === 'm3')).toBe(false)
  })

  it('ignores cuts outside the loaded page and handles no data', () => {
    expect(placeMemoryEvents(messages, undefined)).toEqual({ dividers: {}, chips: {} })
    const p = placeMemoryEvents(messages, { compactions: [{ cut_message_id: 'zz', summary: '', manual: false, at: 1 }], memories: [] })
    expect(p.dividers).toEqual({})
  })
})

describe('isCompactCommand', () => {
  it('matches /compact and /压缩 alone only', () => {
    expect(isCompactCommand(' /compact ')).toBe(true)
    expect(isCompactCommand('/压缩')).toBe(true)
    expect(isCompactCommand('/compact please')).toBe(false)
    expect(isCompactCommand('compact')).toBe(false)
  })
})

describe('memory chips', () => {
  it('leaves an unmatched proposal read without repeating confirmation', async () => {
    const events = { compactions: [], memories: [mem({ status: 'proposed' })] }
    const request = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === 'POST') throw new TypeError('offline')
      return new Response(JSON.stringify(events), { headers: { 'Content-Type': 'application/json' } })
    })
    vi.stubGlobal('fetch', request)
    function Reply() {
      const layer = useConversationMemoryLayer('c1', messages, false)
      return <article>本轮回答{layer.afterMessage(messages[1])}</article>
    }
    try {
      render(<QueryClientProvider client={new QueryClient()}><Reply /></QueryClientProvider>)
      fireEvent.click(await screen.findByRole('button', { name: '记住' }))
      fireEvent.click(await screen.findByRole('button', { name: '核对记忆状态' }))
      fireEvent.click(await screen.findByRole('button', { name: '按已读状态继续' }))
      expect(screen.getByRole('status')).toHaveTextContent('仍无法确认')
      expect(screen.getByRole('button', { name: '记住' })).toBeDisabled()
      expect(request.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
    } finally {
      vi.unstubAllGlobals()
    }
  })
  it.each([['proposed', '记住'], ['proposed', '不用'], ['active', /撤销/]] as const)('shows scoped failure for %s / %s', async (status, action) => {
    const events = { compactions: [], memories: [mem({ status })] }
    vi.stubGlobal('fetch', vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => init?.method === 'POST'
      ? new Response('{}', { status: 503 })
      : new Response(JSON.stringify(events), { headers: { 'Content-Type': 'application/json' } })))
    function Reply() {
      const layer = useConversationMemoryLayer('c1', messages, false)
      return <article>本轮回答{layer.afterMessage(messages[1])}</article>
    }
    try {
      render(<QueryClientProvider client={new QueryClient()}><Reply /></QueryClientProvider>)
      fireEvent.click(await screen.findByRole('button', { name: action }))
      expect(await screen.findByRole('alert')).toHaveTextContent('记忆')
      expect(screen.getByRole('button', { name: action })).toBeEnabled()
      expect(screen.getByText('本轮回答')).toBeInTheDocument()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('shows 已记住 · 撤销 and reverts on click', () => {
    const onAction = vi.fn()
    render(<MemoryChipRow items={[mem({ op: 'update', replaced_content: '旧的' })]} onAction={onAction} />)
    expect(screen.getByText('已更新记忆')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '撤销：用户只用 CPU' }))
    expect(onAction).toHaveBeenCalledWith('m1', 'revert')
  })

  it('asks before saving a global memory', () => {
    const onAction = vi.fn()
    render(<MemoryChipRow items={[mem({ status: 'proposed', op: 'propose' })]} onAction={onAction} />)
    expect(screen.getByText('要记住这条吗？')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '记住' }))
    fireEvent.click(screen.getByRole('button', { name: '不用' }))
    expect(onAction.mock.calls).toEqual([['m1', 'confirm'], ['m1', 'reject']])
  })

  it('shows reverted and rejected states without actions', () => {
    render(<MemoryChipRow items={[mem({ id: 'a', status: 'deleted' }), mem({ id: 'b', status: 'rejected' })]} onAction={vi.fn()} />)
    expect(screen.getByText(/已撤销/)).toBeInTheDocument()
    expect(screen.getByText(/未记住/)).toBeInTheDocument()
    expect(screen.queryByRole('button')).toBeNull()
  })
})

describe('CompactionDivider', () => {
  it('expands to the summary', () => {
    render(<CompactionDivider record={{ cut_message_id: 'u2', summary: '## 目标\n复现 GCN', manual: false, at: 1, pressure_before: 15400, pressure_after: 7100 }} />)
    const toggle = screen.getByRole('button', { name: /查看摘要/ })
    expect(screen.queryByLabelText('压缩摘要')).toBeNull()
    fireEvent.click(toggle)
    expect(screen.getByLabelText('压缩摘要')).toHaveTextContent('复现 GCN')
    expect(screen.getByText(/15.4k → 7.1k/)).toBeInTheDocument()
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
  })
})
