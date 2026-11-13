import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'

import { useNotebookSources } from '@/api/notebooks'
import type { NotebookSource } from '@/types/notebook'

import { SourcesPanel } from './SourcesPanel'

const notebookId = 'nb-1'
const sources = [
  { id: 's1', title: '来源甲', kind: 'text', enabled: false, status: 'ready' },
  { id: 's2', title: '来源乙', kind: 'text', enabled: false, status: 'ready' },
] as NotebookSource[]

function Workspace() {
  const query = useNotebookSources(notebookId)
  return <SourcesPanel notebookId={notebookId} sources={query.data ?? []} loading={query.isLoading}
    chunks={{ byRef: {}, titleByPrefix: {}, sourceIdByPrefix: {} }} onAsk={() => {}} />
}

afterEach(() => vi.unstubAllGlobals())

it.each([0, 1])('keeps the whole source batch locked and preserves the unrelated success (failure releases at step %i)', async (failureOrder) => {
  const user = userEvent.setup()
  const writes: string[] = []
  const releases: Record<string, () => void> = {}
  const server = sources.map((source) => ({ ...source }))
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method !== 'PATCH') return Response.json(server)
    const id = url.split('/').at(-1)!
    writes.push(id)
    await new Promise<void>((resolve) => { releases[id] = resolve })
    if (id === 's1') return Response.json({}, { status: 503 })
    server[1].enabled = true
    return Response.json(server[1])
  }))
  render(<QueryClientProvider client={new QueryClient()}><Workspace /></QueryClientProvider>)
  const selectAll = await screen.findByRole('checkbox', { name: '全选来源' })
  await user.click(selectAll)
  const row = screen.getByRole('checkbox', { name: '在对话中使用 来源甲' })
  expect(row).toBeDisabled()
  await waitFor(() => expect(writes).toEqual(['s1', 's2']))
  const first = failureOrder === 0 ? 's1' : 's2'
  const last = first === 's1' ? 's2' : 's1'
  await act(async () => releases[first]())
  expect(selectAll).toBeDisabled()
  await act(async () => releases[last]())
  expect(await screen.findByRole('alert')).toHaveTextContent('选择未能保存')
  await waitFor(() => expect(selectAll).toBeEnabled())
  expect(row).not.toBeChecked()
  expect(screen.getByRole('checkbox', { name: '在对话中使用 来源乙' })).toBeChecked()
})
