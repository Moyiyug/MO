import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'

import { NotebookListView } from './NotebookListView'

const page = { items: [{ id: 'n1', title: '旧笔记本', status: 'active', source_count: 1, note_count: 0, message_count: 0, task_titles: [], created_at: '', updated_at: '' }], total: 1 }
const failedResponse = () => Response.json({ detail: 'private detail' }, { status: 503 })

function renderList() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<MemoryRouter><QueryClientProvider client={client}><NotebookListView /></QueryClientProvider></MemoryRouter>)
}

afterEach(() => vi.unstubAllGlobals())

it('preserves prior notebooks on a failed search without showing a false no-match', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    if (url.includes('/task-options')) return Response.json([])
    return url.includes('&q=') ? failedResponse() : Response.json(page)
  }))
  renderList()
  expect(await screen.findByRole('link', { name: /旧笔记本/ })).toBeInTheDocument()
  const search = screen.getByRole('textbox', { name: '搜索笔记本' })
  fireEvent.change(search, { target: { value: '匹配词' } })
  expect(await screen.findByText('状态暂未同步')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: /旧笔记本/ })).toBeInTheDocument()
  expect(screen.queryByText('无匹配结果')).toBeNull()
  expect(search).toHaveValue('匹配词')
})

it('retains rename input after failure', async () => {
  const user = userEvent.setup()
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url.includes('/task-options')) return Response.json([])
    return init?.method === 'PATCH' ? failedResponse() : Response.json(page)
  }))
  renderList()
  await user.click(await screen.findByRole('button', { name: /旧笔记本 更多操作/ }))
  await user.click(screen.getByRole('menuitem', { name: '重命名' }))
  const dialog = screen.getByRole('dialog')
  const input = within(dialog).getByRole('textbox', { name: '新名称' })
  await user.clear(input)
  await user.type(input, '草稿')
  await user.click(within(dialog).getByRole('button', { name: '保存' }))
  expect(await within(dialog).findByRole('alert')).toHaveTextContent('笔记本名称没有保存')
  expect(input).toHaveValue('草稿')
})
