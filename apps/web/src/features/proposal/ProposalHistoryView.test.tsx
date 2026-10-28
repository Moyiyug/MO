import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { ProposalSummary } from '@/types/proposal'

import { ProposalHistoryView } from './ProposalHistoryView'
import { groupLabel, timeLabel } from './proposalDisplay'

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

  it('shows heading, back link, and timeline cards', () => {
    renderHistory()
    expect(screen.getByRole('heading', { name: '开题时间线' })).toBeTruthy()
    expect(screen.getByRole('link', { name: '返回' })).toHaveAttribute('href', '/proposals')
    expect(screen.getByRole('button', { name: /图谱验证/ })).toBeTruthy()
    expect(screen.getByRole('button', { name: /检索增强/ })).toBeTruthy()
  })

  it('filters cards by search and shows no-match empty state', () => {
    renderHistory()
    const box = screen.getByRole('textbox', { name: '搜索开题' })
    fireEvent.change(box, { target: { value: '检索' } })
    expect(screen.getByRole('button', { name: /检索增强/ })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /图谱验证/ })).toBeNull()
    fireEvent.change(box, { target: { value: 'zzz' } })
    expect(screen.getByText('没有匹配的开题')).toBeTruthy()
  })

  it('shows empty state with link when no proposals', () => {
    mockData = []
    renderHistory()
    expect(screen.getByText('还没有开题')).toBeTruthy()
    expect(screen.getByRole('link', { name: '去开题' })).toHaveAttribute('href', '/proposals')
  })

  it('marks cards with stage class, chip, and 5-segment progress', () => {
    mockData = [row({ id: '3', title: '同题', conversation_id: 'c3', stage: 'converge' })]
    renderHistory()
    const card = screen.getByRole('button', { name: /同题/ })
    expect(card.className).toContain('mo-pr-tl-card')
    expect(card.getAttribute('data-stage')).toBe('converge')
    expect(card.querySelector('.mo-pr-tag.is-stage-converge')?.textContent).toBe('收敛')
    expect(card.querySelectorAll('.mo-pr-tl-progress i')).toHaveLength(5)
    expect(card.querySelectorAll('.mo-pr-tl-progress i.is-on')).toHaveLength(3)
  })
})

describe('history grouping', () => {
  const now = new Date('2026-10-28T15:00:00')
  it('groups by relative date', () => {
    expect(groupLabel('2026-10-28T09:00:00', now)).toBe('今天')
    expect(groupLabel('2026-10-27T09:00:00', now)).toBe('昨天')
    expect(groupLabel('2026-10-24T09:00:00', now)).toBe('本周')
    expect(groupLabel('2026-10-10T09:00:00', now)).toBe('本月')
    expect(groupLabel('2026-08-01T09:00:00', now)).toBe('更早')
  })
  it('formats time label', () => {
    expect(timeLabel('2026-10-28T09:05:00', now)).toBe('09:05')
    expect(timeLabel('2026-08-01T09:00:00', now)).toBe('8月1日')
  })
})
