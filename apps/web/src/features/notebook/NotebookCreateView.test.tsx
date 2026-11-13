import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { expect, it, vi } from 'vitest'

import { NotebookCreateView } from './NotebookCreateView'

const create = vi.hoisted(() => vi.fn().mockResolvedValue({ id: 'notebook-1' }))
vi.mock('@/api/conversations', () => ({ useCreateConversation: () => ({ mutateAsync: create, isPending: false }) }))

it('opens the creation page without creating until explicitly confirmed', async () => {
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
