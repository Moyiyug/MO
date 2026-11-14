import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { ProposalSummary } from '@/types/proposal'
import { useAgentUiStore } from '@/stores/agentUiStore'

import { ProposalListView } from './ProposalListView'

const navigate = vi.fn()
const createProposal = vi.fn()
const refetch = vi.fn()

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
    refetch,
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
    refetch.mockReset()
  })

  it('presents a blank research editor and history without example shortcuts', () => {
    renderHub()
    expect(screen.getByRole('heading', { name: '开题工作台' })).toBeTruthy()
    expect(screen.getByRole('textbox', { name: '研究想法' })).not.toHaveAttribute('placeholder')
    expect(screen.queryByRole('group', { name: '研究想法示例' })).toBeNull()
    expect(screen.queryByRole('heading', { name: '试跑实验样例' })).toBeNull()
    expect(screen.queryByRole('button', { name: /^历史$/ })).toBeNull()
  })

  it('submits a typed idea with the selected guided depth', async () => {
    createProposal.mockResolvedValue({ conversation_id: 'guided' })
    renderHub()
    const seed = screen.getByRole('textbox', { name: '研究想法' })
    fireEvent.change(seed, { target: { value: '比较两种策略的适应速度。' } })
    expect(createProposal).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: '分步开题' }))
    const deep = screen.getByRole('radio', { name: /深入/ })
    expect(deep).toHaveAttribute('type', 'radio')
    fireEvent.click(deep)
    fireEvent.click(screen.getByRole('button', { name: '开始开题' }))
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/proposals/guided', { state: { returnToPreviousEntry: true } }))
    expect(createProposal).toHaveBeenCalledWith({ seed: '比较两种策略的适应速度。', depth: 'deep', mode: 'guided' })
  })

  it('requires a list read after a lost create response and offers the matching record without replaying the write', async () => {
    createProposal.mockRejectedValue(new TypeError('Connection interrupted'))
    refetch.mockResolvedValue({ data: [...mockData, row({ id: 'new', conversation_id: 'new', title: '待核对的新记录', seed: '待核对的想法' })] })
    renderHub()
    const seed = screen.getByRole('textbox', { name: '研究想法' })
    fireEvent.change(seed, { target: { value: '待核对的想法' } })
    const start = screen.getByRole('button', { name: '开始开题' })
    fireEvent.click(start)
    const check = await screen.findByRole('button', { name: '核对开题列表' })
    expect(start).toBeDisabled()
    expect(seed).toHaveValue('待核对的想法')
    fireEvent.click(check)
    const candidate = await screen.findByRole('button', { name: '待核对的新记录' })
    expect(navigate).not.toHaveBeenCalled()
    expect(createProposal).toHaveBeenCalledTimes(1)
    fireEvent.click(candidate)
    expect(navigate).toHaveBeenCalledWith('/proposals/new', { state: { returnToPreviousEntry: true } })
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

beforeEach(() => useAgentUiStore.getState().clearDraft('proposal-entry'))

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
