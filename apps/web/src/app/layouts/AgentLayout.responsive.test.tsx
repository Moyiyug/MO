import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useAgentUiStore } from '@/stores/agentUiStore'

import { AgentLayout } from './AgentLayout'

describe('AgentLayout responsive frame', () => {
  let mediaChangeListener: ((event: MediaQueryListEvent) => void) | undefined

  beforeEach(() => {
    useAgentUiStore.setState({ sidebarOpen: false })
    vi.useFakeTimers()
    mediaChangeListener = undefined
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockReturnValue({
        matches: false,
        media: '(min-width: 768px)',
        onchange: null,
        addEventListener: vi.fn(
          (type: string, listener: (event: MediaQueryListEvent) => void) => {
            if (type === 'change') mediaChangeListener = listener
          },
        ),
        removeEventListener: vi.fn(),
        addListener: vi.fn(),
        removeListener: vi.fn(),
        dispatchEvent: vi.fn(),
      }),
    )
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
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
    const closeButton = within(drawer).getByRole('button', { name: '关闭' })
    const lastButton = within(drawer).getByRole('button', { name: '第一项' })
    expect(closeButton).toHaveFocus()

    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true })
    expect(lastButton).toHaveFocus()
    fireEvent.keyDown(document, { key: 'Tab' })
    expect(closeButton).toHaveFocus()

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('dialog', { name: '会话列表' })).not.toBeInTheDocument()
    expect(document.body.style.overflow).toBe('')
    expect(screen.getByRole('button', { name: '打开会话' })).toHaveFocus()
  })

  it('closes the mobile modal when the viewport enters the desktop breakpoint', () => {
    const router = createMemoryRouter(
      [
        {
          path: '/agent/:conversationId',
          element: (
            <AgentLayout
              sidebar={<button type="button">Desktop conversation</button>}
            />
          ),
          children: [{ index: true, element: <p>Timeline</p> }],
        },
      ],
      { initialEntries: ['/agent/conversation-1'] },
    )
    render(<RouterProvider router={router} />)

    fireEvent.click(screen.getByRole('button', { name: '打开会话' }))
    expect(screen.getByRole('dialog', { name: '会话列表' })).toBeInTheDocument()
    expect(document.body.style.overflow).toBe('hidden')
    expect(mediaChangeListener).toBeDefined()

    act(() => {
      mediaChangeListener?.({ matches: true } as MediaQueryListEvent)
    })

    expect(screen.queryByRole('dialog', { name: '会话列表' })).not.toBeInTheDocument()
    expect(document.querySelector('[aria-hidden="true"].fixed.inset-0')).toBeNull()
    expect(document.body.style.overflow).toBe('')
    expect(
      within(screen.getByRole('complementary', { name: '会话列表' })).getByRole(
        'button',
        { name: 'Desktop conversation' },
      ),
    ).toBeInTheDocument()
  })
})
