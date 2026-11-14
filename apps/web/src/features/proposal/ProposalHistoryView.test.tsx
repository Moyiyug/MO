import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { ProposalSummary } from '@/types/proposal'
import { MOError } from '@/api/client'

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

let mockData: ProposalSummary[] | undefined
let mockError = false
const refetch = vi.fn()
const remove = vi.fn()

vi.mock('@/api/proposals', () => ({
  useProposals: () => ({
    isLoading: false,
    isError: mockError,
    refetch,
    data: mockData,
  }),
  useDeleteProposal: () => ({ mutateAsync: remove, isPending: false }),
}))

function renderHistory() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <ProposalHistoryView />,
    { wrapper: ({ children }) => <QueryClientProvider client={qc}><MemoryRouter>{children}</MemoryRouter></QueryClientProvider> },
  )
}

describe('ProposalHistoryView', () => {
  beforeEach(() => {
    mockError = false
    remove.mockReset().mockResolvedValue(undefined)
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

  it('shows a creation link for a successfully loaded empty history', () => {
    mockData = []
    renderHistory()
    expect(screen.getByText('还没有开题。')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '前往开题首页' })).toHaveAttribute('href', '/proposals#proposal-seed')
  })

  it('retains cached records and the search after a failed refresh', () => {
    const tree = () => <MemoryRouter><ProposalHistoryView /></MemoryRouter>
    const { rerender } = render(tree())
    const search = screen.getByRole('textbox', { name: '搜索开题' })
    fireEvent.change(search, { target: { value: '无结果' } })
    expect(screen.getByText('没有匹配的开题。')).toBeInTheDocument()
    mockError = true
    rerender(tree())
    expect(screen.getByRole('alert')).toHaveTextContent('刷新失败')
    expect(screen.getByRole('textbox', { name: '搜索开题' })).toHaveValue('无结果')
    fireEvent.click(screen.getByRole('button', { name: '清除搜索' }))
    expect(screen.getByRole('button', { name: /继续全景：图谱验证/ })).toBeInTheDocument()
  })

  it('shows heading, back link, and both grid cards', () => {
    renderHistory()
    expect(screen.getByRole('heading', { name: '全部开题' })).toBeTruthy()
    expect(screen.getByRole('link', { name: /返回/ })).toHaveAttribute('href', '/proposals')
    expect(screen.getByRole('button', { name: /继续全景：图谱验证/ })).toBeTruthy()
    expect(screen.getByRole('button', { name: /继续开题：检索增强/ })).toBeTruthy()
  })

  it('filters cards by search', () => {
    renderHistory()
    fireEvent.change(screen.getByRole('textbox', { name: '搜索开题' }), {
      target: { value: '检索' },
    })
    expect(screen.getByRole('button', { name: /继续开题：检索增强/ })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /图谱验证/ })).toBeNull()
  })

  it('asks before deleting a proposal and preserves unrelated history and search', async () => {
    const { rerender } = renderHistory()
    fireEvent.change(screen.getByRole('textbox', { name: '搜索开题' }), { target: { value: '图谱' } })
    const trigger = screen.getByRole('button', { name: '删除开题「图谱验证」' })
    fireEvent.click(trigger)
    const confirmation = screen.getByRole('dialog', { name: '删除「图谱验证」？' })
    expect(confirmation).toHaveTextContent('已派生的研究任务仍可使用')
    expect(remove).not.toHaveBeenCalled()
    fireEvent.click(within(confirmation).getByRole('button', { name: '取消' }))
    expect(remove).not.toHaveBeenCalled()

    fireEvent.click(trigger)
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: '删除' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(remove).toHaveBeenCalledExactlyOnceWith('c1')
    mockData = mockData?.filter((p) => p.conversation_id !== 'c1')
    rerender(<ProposalHistoryView />)
    expect(screen.getByRole('textbox', { name: '搜索开题' })).toHaveValue('图谱')
    fireEvent.click(screen.getByRole('button', { name: '清除搜索' }))
    expect(screen.getByRole('button', { name: /继续开题：检索增强/ })).toBeInTheDocument()
  })

  it('keeps the record and explains why a running proposal cannot be deleted', async () => {
    remove.mockRejectedValue(new MOError(409, 'PROPOSAL_BUSY', 'Active turn'))
    renderHistory()
    fireEvent.click(screen.getByRole('button', { name: '删除开题「图谱验证」' }))
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: '删除' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('这条开题仍有进行中的对话，请结束后重试。')
    fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: '取消' }))
    expect(screen.getByRole('button', { name: /继续全景：图谱验证/ })).toBeInTheDocument()
  })

  it('marks grid cards with stage data and class, no summary slot', () => {
    mockError = false
    mockData = [row({ id: '3', title: '同题', seed: '同题', direction: null, conversation_id: 'c3' })]
    renderHistory()
    const card = screen.getByRole('button', { name: /继续全景：同题/ })
    expect(card.className).toContain('mo-pr-grid-card')
    expect(card.className).toContain('is-stage-landscape')
    expect(card.getAttribute('data-stage')).toBe('landscape')
    expect(card.querySelector('.mo-pr-card-summary')).toBeNull()
    expect(card.querySelector('.mo-pr-tag.is-stage-landscape')).toBeTruthy()
  })
})

it('shows an actionable initial error instead of claiming there is no history', () => {
  mockData = undefined
  mockError = true
  renderHistory()
  expect(screen.getByRole('alert')).toHaveTextContent('暂时无法加载')
  expect(screen.queryByText('还没有开题。')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '重试' }))
  expect(refetch).toHaveBeenCalled()
})
