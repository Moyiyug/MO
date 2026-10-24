import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { ProposalSummary } from '@/types/proposal'

import { ProposalListView } from './ProposalListView'

const navigate = vi.fn()

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return {
    ...actual,
    useNavigate: () => navigate,
  }
})

function row(over: Partial<ProposalSummary> = {}): ProposalSummary {
  return {
    id: '1',
    conversation_id: 'c1',
    title: '图谱验证',
    seed: 's',
    stage: 'landscape',
    depth: 'fast',
    direction: null,
    task_count: 0,
    updated_at: '2026-10-24T12:00:00Z',
    ...over,
  }
}

let mockData: ProposalSummary[] = [row()]

vi.mock('@/api/proposals', () => ({
  useProposals: () => ({
    isLoading: false,
    isError: false,
    data: mockData,
  }),
  useCreateProposal: () => ({ isPending: false, mutateAsync: vi.fn() }),
}))

function renderHub() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <ProposalListView />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('ProposalListView hub', () => {
  beforeEach(() => {
    mockData = [row()]
    navigate.mockReset()
  })

  it('uses MoMark and has no 历史 popover button', () => {
    renderHub()
    expect(screen.getByRole('img', { name: 'MO' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /^历史$/ })).toBeNull()
  })

  it('shows float recent card and 全部历史 for a single proposal', () => {
    renderHub()
    expect(screen.getByRole('button', { name: /继续全景：图谱验证/ })).toBeTruthy()
    expect(screen.getByRole('button', { name: /^全部历史$/ })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /展开全部/ })).toBeNull()
  })

  it('全部历史 navigates to /proposals/history', () => {
    renderHub()
    fireEvent.click(screen.getByRole('button', { name: /^全部历史$/ }))
    expect(navigate).toHaveBeenCalledWith('/proposals/history')
  })

  it('shows 展开全部 and navigates to /proposals/history when more than RECENT_N', () => {
    mockData = Array.from({ length: 5 }, (_, i) =>
      row({
        id: String(i + 1),
        conversation_id: `c${i + 1}`,
        title: i === 0 ? '图谱验证' : `开题 ${i + 1}`,
        updated_at: `2026-10-2${4 - i}T12:00:00Z`,
      }),
    )
    renderHub()
    const expand = screen.getByRole('button', { name: /展开全部（5）/ })
    fireEvent.click(expand)
    expect(navigate).toHaveBeenCalledWith('/proposals/history')
  })
})
