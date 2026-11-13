import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useAgentUiStore } from '@/stores/agentUiStore'
import { notebookKeys } from '@/api/notebooks'

import { DiscoverSourcesDialog } from './DiscoverSourcesDialog'
import { paperLine } from './notebookText'

const RUN = {
  id: 'r1', goal: '学 HNSW', status: 'done', created_at: '2026-10-23T00:00:00Z',
  papers: [
    { kind: 'paper', key: 'arxiv:1603.09320', title: 'Efficient and robust ANN search using HNSW graphs', url: 'https://arxiv.org/abs/1603.09320',
      add_ref: 'arxiv:1603.09320', score: 0.9, authors: ['Yu A. Malkov', 'D. A. Yashunin'], year: 2016, role: 'original', reason: '提出了 HNSW', fulltext: true },
  ],
  repos: [
    { kind: 'repo', key: 'https://github.com/nmslib/hnswlib', title: 'nmslib/hnswlib', url: 'https://github.com/nmslib/hnswlib',
      add_ref: 'https://github.com/nmslib/hnswlib', score: 0.8, stars: 4000, in_notebook: true },
  ],
  notes: [],
}

afterEach(() => {
  vi.unstubAllGlobals()
  useAgentUiStore.getState().closeDiscover()
})

describe('DiscoverSourcesDialog', () => {
  it.each(['existing', 'failed', 'unchanged'] as const)('checks current eligibility before adding (%s)', async (outcome) => {
    const add = vi.fn()
    let reads = 0
    let release: (() => void) | undefined
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/sources/batch')) {
        add(init?.body)
        return Response.json({ added: 1, results: [{ ref: RUN.papers[0].add_ref, ok: true }] })
      }
      reads += 1
      if (reads === 1) return Response.json(RUN)
      await new Promise<void>((resolve) => { release = resolve })
      if (outcome === 'failed') return Response.json({}, { status: 503 })
      return Response.json(outcome === 'existing' ? { ...RUN, papers: [{ ...RUN.papers[0], in_notebook: true }] } : RUN)
    }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    useAgentUiStore.getState().openDiscover('nb-1')
    render(<QueryClientProvider client={client}><DiscoverSourcesDialog notebookId="nb-1" /></QueryClientProvider>)
    const choice = await screen.findByLabelText(/选择 Efficient/)
    await userEvent.click(choice)
    const submit = screen.getByRole('button', { name: '加入 1 个来源' })
    fireEvent.click(submit)
    fireEvent.click(submit)
    await waitFor(() => expect(reads).toBe(2))
    expect(choice).toBeChecked()
    expect(choice).toBeDisabled()
    expect(submit).toBeDisabled()
    expect(add).not.toHaveBeenCalled()
    await act(async () => release?.())
    if (outcome === 'unchanged') {
      expect(await screen.findByText('已加入')).toBeInTheDocument()
      expect(add).toHaveBeenCalledTimes(1)
    } else if (outcome === 'failed') {
      expect(await screen.findByRole('button', { name: '重试读取' })).toBeEnabled()
      expect(choice).toBeChecked()
      expect(add).not.toHaveBeenCalled()
    } else {
      expect(await screen.findByText('候选资格已变化')).toBeInTheDocument()
      expect(screen.queryByLabelText(/选择 Efficient/)).toBeNull()
      expect(add).not.toHaveBeenCalled()
    }
  })
  it('keeps picks during a failed refresh and excludes candidates found in the notebook when reads recover', async () => {
    const add = vi.fn()
    let status: 'fresh' | 'failed' | 'existing' = 'fresh'
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/sources/batch')) {
        add(init?.body)
        return Response.json({ added: 0, results: [] })
      }
      if (status === 'failed') return Response.json({}, { status: 503 })
      return Response.json(status === 'existing' ? {
        ...RUN, papers: [{ ...RUN.papers[0], in_notebook: true }],
      } : RUN)
    }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    useAgentUiStore.getState().openDiscover('nb-1')
    render(<QueryClientProvider client={client}><DiscoverSourcesDialog notebookId="nb-1" /></QueryClientProvider>)
    await userEvent.click(await screen.findByLabelText(/选择 Efficient/))
    status = 'failed'
    await act(() => client.invalidateQueries({ queryKey: notebookKeys.discover('nb-1') }))
    await screen.findByText('状态暂未同步')
    const addButton = screen.getByRole('button', { name: '加入 1 个来源' })
    expect(addButton).toBeDisabled()
    expect(screen.getByLabelText(/选择 Efficient/)).toBeChecked()
    await userEvent.click(addButton)
    status = 'existing'
    await userEvent.click(screen.getByRole('button', { name: '重试读取' }))
    expect(await screen.findByRole('button', { name: '加入来源' })).toBeDisabled()
    expect(add).not.toHaveBeenCalled()
  })
  it('shows per-item outcomes and retries only the still eligible failed candidates', async () => {
    const calls: string[][] = []
    const other = { ...RUN.repos[0], key: 'other', add_ref: 'https://github.com/example/project', title: '另一个仓库', in_notebook: false }
    const results = { ...RUN, repos: [...RUN.repos, other] }
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/sources/batch')) {
        const refs = (JSON.parse(String(init?.body)).items as { ref: string }[]).map(({ ref }) => ref)
        calls.push(refs)
        return Response.json({ added: 1, results: refs.map((ref) => ({
          ref,
          ok: ref !== other.add_ref || calls.length > 1,
          detail: 'private error detail',
        })) })
      }
      return Response.json(results)
    }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    useAgentUiStore.getState().openDiscover('nb-1', '预填目标')
    render(<QueryClientProvider client={client}><DiscoverSourcesDialog notebookId="nb-1" /></QueryClientProvider>)
    await userEvent.click(await screen.findByLabelText(/选择 Efficient/))
    await userEvent.click(screen.getByLabelText('选择 另一个仓库'))
    await userEvent.click(screen.getByRole('button', { name: '加入 2 个来源' }))
    expect(await screen.findByText('已加入')).toBeInTheDocument()
    expect(screen.getByText('加入失败')).toBeInTheDocument()
    expect(screen.queryByText('private error detail')).toBeNull()
    expect(screen.getByLabelText('学习目标')).toHaveValue('预填目标')
    expect(screen.getByLabelText('选择 另一个仓库')).toBeChecked()
    await userEvent.click(screen.getByRole('button', { name: '加入 1 个来源' }))
    expect(calls).toEqual([[RUN.papers[0].add_ref, other.add_ref], [other.add_ref]])
  })

  it('reconciles a selected candidate that is added elsewhere', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Response.json(RUN)))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    useAgentUiStore.getState().openDiscover('nb-1')
    render(<QueryClientProvider client={client}><DiscoverSourcesDialog notebookId="nb-1" /></QueryClientProvider>)
    await userEvent.click(await screen.findByLabelText(/选择 Efficient/))
    act(() => client.setQueryData(notebookKeys.discover('nb-1'), {
      ...RUN,
      papers: [{ ...RUN.papers[0], in_notebook: true }],
    }))
    expect(await screen.findByRole('button', { name: '加入来源' })).toBeDisabled()
  })
  it('shows papers and repos, marks existing ones, and batch-adds the picked items', async () => {
    const calls: { url: string; body?: string }[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), body: init?.body as string | undefined })
      if (String(url).endsWith('/sources/batch')) {
        return new Response(JSON.stringify({ added: 1, results: [{ ref: 'arxiv:1603.09320', ok: true }] }), { status: 200 })
      }
      return new Response(JSON.stringify(RUN), { status: 200 })
    }))
    useAgentUiStore.getState().openDiscover('nb-1')
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <DiscoverSourcesDialog notebookId="nb-1" />
      </QueryClientProvider>,
    )
    await userEvent.click(await screen.findByText('推荐理由'))
    expect(screen.getByText('提出了 HNSW')).toBeVisible()
    expect(screen.getByText('原始论文')).toBeInTheDocument()
    expect(screen.getByLabelText('已在笔记本中')).toBeInTheDocument()
    await userEvent.click(screen.getByLabelText(/选择 Efficient/))
    await userEvent.click(screen.getByRole('button', { name: /加入 1 个来源/ }))
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/sources/batch'))).toBe(true))
    const batch = calls.find((c) => c.url.endsWith('/sources/batch'))
    expect(JSON.parse(batch?.body ?? '{}')).toEqual({ items: [{ kind: 'paper', ref: 'arxiv:1603.09320' }] })
  })

  it('formats paper source lines', () => {
    const base = { id: 's', notebook_id: 'n', ref: 'S1', ordinal: 1, kind: 'paper' as const, title: 'HNSW', status: 'ready' as const, enabled: true,
      task_id: null, task_status: null, url: null, mime_type: null, char_count: 0, chunk_count: 0, error_message: null, created_at: '', updated_at: '' }
    expect(paperLine({ ...base, paper: { authors: ['Yu A. Malkov', 'B'], year: '2016', pages: 13 } })).toBe('Malkov 等 · 2016 · 13 页')
    expect(paperLine({ ...base, paper: { authors: ['X Y'], abstract_only: true } })).toBe('Y · 仅摘要')
  })
})
