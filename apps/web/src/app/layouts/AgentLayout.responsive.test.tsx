import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useAgentUiStore } from '@/stores/agentUiStore'

import { AgentLayout } from './AgentLayout'

describe('AgentLayout responsive frame', () => {
  beforeEach(() => {
    useAgentUiStore.setState({ sidebarOpen: false })
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('provides an accessible mobile sidebar toggle without compressing the timeline', async () => {
    const router = createMemoryRouter(
      [
        {
          path: '/agent/:conversationId',
          element: (
            <AgentLayout
              sidebar={
                <div>
                  <button type="button">第一项</button>
                  <p>Conversation navigation</p>
                </div>
              }
            />
          ),
          children: [{ index: true, element: <p>Long message timeline</p> }],
        },
      ],
      { initialEntries: ['/agent/conversation-1'] },
    )

    render(<RouterProvider router={router} />)

    const toggle = screen.getByRole('button', { name: '打开会话' })
    const timeline = screen.getByRole('region', { name: 'Agent 对话' })

    expect(toggle).toHaveAttribute('aria-controls', 'agent-conversation-drawer')
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(timeline).toHaveClass('min-w-0', 'overflow-hidden')

    toggle.focus()
    fireEvent.click(toggle)
    const drawer = screen.getByRole('dialog', { name: '会话列表' })
    expect(screen.getByRole('button', { name: '收起会话' })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
    expect(drawer).toHaveAttribute('aria-modal', 'true')
    expect(drawer).toHaveClass('fixed', 'h-full', 'min-w-0', 'flex-col')
    const scrollRegion = within(drawer)
      .getByText('Conversation navigation')
      .closest('.overflow-y-auto')
    expect(scrollRegion).toHaveClass('min-h-0', 'overflow-y-auto')
    expect(document.body.style.overflow).toBe('hidden')

    act(() => vi.advanceTimersByTime(100))
    expect(within(drawer).getByRole('button', { name: '关闭' })).toHaveFocus()

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('dialog', { name: '会话列表' })).not.toBeInTheDocument()
    expect(document.body.style.overflow).toBe('')
    expect(screen.getByRole('button', { name: '打开会话' })).toHaveFocus()
  })
})
