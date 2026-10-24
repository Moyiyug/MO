import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { ProposalSummary } from '@/types/proposal'

import { ProposalHistoryView } from './ProposalHistoryView'

function row(over: Partial<ProposalSummary> = {}): ProposalSummary {
  return {
    id: '1',
    conversation_id: 'c1',
    title: '图谱验证',
    seed: '图谱种子',
    stage: 'landscape',
    depth: 'fast',
    direction: null,
    task_count: 0,
    updated_at: '2026-10-24T12:00:00Z',
    ...over,
  }
}

let mockData: ProposalSummary[] = []

vi.mock('@/api/proposals', () => ({
  useProposals: () => ({
    isLoading: false,
    isError: false,
    data: mockData,
  }),
}))

function renderHistory() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ProposalHistoryView />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('ProposalHistoryView', () => {
  beforeEach(() => {
    mockData = [
      row({ id: '1', title: '图谱验证', seed: '图谱种子', updated_at: '2026-10-24T12:00:00Z' }),
      row({
        id: '2',
        conversation_id: 'c2',
        title: '检索增强',
        seed: 'RAG 想法',
        stage: 'intake',
        updated_at: '2026-10-23T12:00:00Z',
      }),
    ]
  })

  it('shows heading, back link, and both grid cards', () => {
    renderHistory()
    expect(screen.getByRole('heading', { name: '全部开题' })).toBeTruthy()
    expect(screen.getByRole('link', { name: /返回/ })).toHaveAttribute('href', '/proposals')
    expect(screen.getByRole('button', { name: /图谱验证/ })).toBeTruthy()
    expect(screen.getByRole('button', { name: /检索增强/ })).toBeTruthy()
  })

  it('filters cards by search', () => {
    renderHistory()
    fireEvent.change(screen.getByRole('textbox', { name: '搜索开题' }), {
      target: { value: '检索' },
    })
    expect(screen.getByRole('button', { name: /检索增强/ })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /图谱验证/ })).toBeNull()
  })

  it('marks grid cards with stage data and class, no summary slot', () => {
    mockData = [row({ id: '3', title: '同题', seed: '同题', direction: null, conversation_id: 'c3' })]
    renderHistory()
    const card = screen.getByRole('button', { name: /同题/ })
    expect(card.className).toContain('mo-pr-grid-card')
    expect(card.className).toContain('is-stage-landscape')
    expect(card.getAttribute('data-stage')).toBe('landscape')
    expect(card.querySelector('.mo-pr-card-summary')).toBeNull()
    expect(card.querySelector('.mo-pr-tag.is-stage-landscape')).toBeTruthy()
  })
})
