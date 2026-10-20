import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { AgentLayout } from './AgentLayout'
import AgentLayoutSource from './AgentLayout.tsx?raw'

describe('AgentLayout notebook frame', () => {
  it('gives the notebook outlet the full width without a conversation sidebar', () => {
    const router = createMemoryRouter(
      [{ path: '/agent/:id', element: <AgentLayout />, children: [{ index: true, element: <p>Notebook body</p> }] }],
      { initialEntries: ['/agent/n1'] },
    )
    render(<RouterProvider router={router} />)
    const region = screen.getByRole('region', { name: '笔记本' })
    expect(region).toHaveTextContent('Notebook body')
    expect(region).toHaveClass('min-h-0', 'min-w-0', 'flex-1', 'overflow-hidden')
    expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '打开会话' })).not.toBeInTheDocument()
  })

  it('keeps a min-height zero flex chain so inner columns scroll independently', () => {
    expect(AgentLayoutSource).toContain('h-full min-h-0 min-w-0 overflow-hidden')
    expect(AgentLayoutSource).not.toMatch(/h-\[calc\(/)
  })
})
