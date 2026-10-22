import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useAgentUiStore } from '@/stores/agentUiStore'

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
    expect(await screen.findByText('提出了 HNSW')).toBeInTheDocument()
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
