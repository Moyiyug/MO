import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { expect, it, vi } from 'vitest'

import { NotebookCreateView } from './NotebookCreateView'

const create = vi.hoisted(() => vi.fn().mockResolvedValue({ id: 'notebook-1' }))
vi.mock('@/api/conversations', () => ({ useCreateConversation: () => ({ mutateAsync: create, isPending: false }) }))

it('opens the creation page without creating until explicitly confirmed', async () => {
  create.mockClear()
  render(
    <MemoryRouter initialEntries={['/agent/new']}>
      <Routes>
        <Route path="/agent/new" element={<NotebookCreateView />} />
        <Route path="/agent/notebook-1" element={<p>笔记本详情</p>} />
      </Routes>
    </MemoryRouter>,
  )
  expect(create).not.toHaveBeenCalled()
  const button = screen.getByRole('button', { name: '创建笔记本' })
  fireEvent.click(button)
  fireEvent.click(button)
  expect(await screen.findByText('笔记本详情')).toBeInTheDocument()
  expect(create).toHaveBeenCalledTimes(1)
})

it('keeps the name when creation fails and sends it again only on retry', async () => {
  create.mockClear()
  create.mockRejectedValueOnce(new Error('private detail'))
  const user = userEvent.setup()
  render(<MemoryRouter initialEntries={['/agent/new']}><Routes>
    <Route path="/agent/new" element={<NotebookCreateView />} />
    <Route path="/agent/notebook-1" element={<p>笔记本详情</p>} />
  </Routes></MemoryRouter>)
  const name = screen.getByRole('textbox', { name: '笔记本名称' })
  await user.type(name, '代码阅读')
  await user.click(screen.getByRole('button', { name: '创建笔记本' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('新建笔记本失败')
  expect(name).toHaveValue('代码阅读')
  expect(create).toHaveBeenCalledTimes(1)
  await user.click(screen.getByRole('button', { name: '创建笔记本' }))
  expect(await screen.findByText('笔记本详情')).toBeInTheDocument()
  expect(create.mock.calls).toEqual([[{ title: '代码阅读' }], [{ title: '代码阅读' }]])
})

it('asks to verify the list after a lost create response', async () => {
  create.mockClear()
  create.mockRejectedValueOnce(new TypeError('Failed to fetch'))
  const user = userEvent.setup()
  render(<MemoryRouter initialEntries={['/agent/new']}><NotebookCreateView /></MemoryRouter>)
  await user.click(screen.getByRole('button', { name: '创建笔记本' }))
  expect(await screen.findByText('结果待核对')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '创建笔记本' })).toBeDisabled()
  expect(screen.getByRole('link', { name: '返回笔记本列表' })).toBeInTheDocument()
  expect(create).toHaveBeenCalledTimes(1)
})
