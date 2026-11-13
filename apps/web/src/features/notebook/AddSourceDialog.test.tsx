import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'

import { useAgentUiStore } from '@/stores/agentUiStore'

import { AddSourceDialog } from './AddSourceDialog'

afterEach(() => {
  vi.unstubAllGlobals()
  useAgentUiStore.getState().closeAddSource()
})

it('retains the rejected text and feedback while switching source type', async () => {
  const user = userEvent.setup()
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'private detail' }, { status: 503 })))
  useAgentUiStore.getState().openAddSource('nb-1', 'text')
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <AddSourceDialog notebookId="nb-1" />
  </QueryClientProvider>)
  await user.type(screen.getByRole('textbox', { name: '粘贴文本' }), '保留的正文')
  await user.click(screen.getByRole('button', { name: '添加文本' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('添加失败')
  await user.click(screen.getByRole('button', { name: '返回来源类型' }))
  await user.click(screen.getByRole('button', { name: /^网页/ }))
  expect(screen.queryByRole('textbox', { name: '粘贴文本' })).toBeNull()
  await user.click(screen.getByRole('button', { name: '返回来源类型' }))
  await user.click(screen.getByRole('button', { name: /^粘贴文本/ }))
  expect(screen.getByRole('textbox', { name: '粘贴文本' })).toHaveValue('保留的正文')
  expect(screen.getByRole('alert')).toHaveTextContent('添加失败')
})
