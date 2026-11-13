import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { ProposalSummary } from '@/types/proposal'

import { ProposalListView } from './ProposalListView'

const navigate = vi.fn()
const createProposal = vi.fn()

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
  useCreateProposal: () => ({ isPending: false, mutateAsync: createProposal }),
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
    createProposal.mockReset()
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

it('focuses the new proposal editor without submitting', () => {
  createProposal.mockClear()
  render(<MemoryRouter initialEntries={['/proposals#proposal-seed']}><ProposalListView /></MemoryRouter>)
  expect(screen.getByRole('textbox', { name: '研究想法' })).toHaveFocus()
  expect(createProposal).not.toHaveBeenCalled()
})

it('leaves touch Enter to the editor and retains text on submit failure', async () => {
  const original = window.matchMedia
  try {
    window.matchMedia = vi.fn((query: string) => ({ matches: query === '(pointer: coarse)' }) as MediaQueryList)
    createProposal.mockRejectedValue(new Error('failed'))
    renderHub()
    const seed = screen.getByRole('textbox')
    fireEvent.change(seed, { target: { value: '保留的研究想法' } })
    expect(fireEvent.keyDown(seed, { key: 'Enter' })).toBe(true)
    expect(createProposal).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: '开始开题' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(seed).toHaveValue('保留的研究想法')
  } finally {
    window.matchMedia = original
  }
})

it('opens a recent proposal at its canonical address', () => {
  renderHub()
  fireEvent.click(screen.getByRole('button', { name: /继续全景：图谱验证/ }))
  expect(navigate).toHaveBeenCalledWith('/proposals/c1', { state: { returnToPreviousEntry: true } })
})

it.each(['', ' \n\t '])('ignores desktop Enter when the proposal seed is blank', (value) => {
  createProposal.mockClear()
  renderHub()
  const seed = screen.getByRole('textbox', { name: '研究想法' })
  fireEvent.change(seed, { target: { value } })
  fireEvent.keyDown(seed, { key: 'Enter' })
  expect(createProposal).not.toHaveBeenCalled()
})

it('keeps IME and Shift+Enter in the editor and submits a desktop Enter only once', async () => {
  createProposal.mockClear()
  createProposal.mockResolvedValue({ conversation_id: 'new/1' })
  renderHub()
  const seed = screen.getByRole('textbox')
  fireEvent.change(seed, { target: { value: '中文想法' } })
  fireEvent.compositionStart(seed)
  fireEvent.keyDown(seed, { key: 'Enter' })
  fireEvent.compositionEnd(seed)
  fireEvent.keyDown(seed, { key: 'Enter', isComposing: true })
  fireEvent.keyDown(seed, { key: 'Enter', keyCode: 229 })
  fireEvent.keyDown(seed, { key: 'Enter', shiftKey: true })
  expect(createProposal).not.toHaveBeenCalled()
  fireEvent.keyDown(seed, { key: 'Enter' })
  fireEvent.click(screen.getByRole('button', { name: '开始开题' }))
  await waitFor(() => expect(navigate).toHaveBeenCalledWith('/proposals/new%2F1', { state: { returnToPreviousEntry: true } }))
  expect(createProposal).toHaveBeenCalledTimes(1)
})
