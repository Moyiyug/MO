import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it } from 'vitest'

import { useAgentUiStore } from '@/stores/agentUiStore'

import { AgentLayout } from './AgentLayout'

describe('AgentLayout responsive frame', () => {
  beforeEach(() => {
    useAgentUiStore.setState({ sidebarOpen: false })
  })

  it('provides an accessible mobile sidebar toggle without compressing the timeline', async () => {
    const user = userEvent.setup()
    const router = createMemoryRouter(
      [
        {
          path: '/agent/:conversationId',
          element: <AgentLayout sidebar={<p>Conversation navigation</p>} />,
          children: [{ index: true, element: <p>Long message timeline</p> }],
        },
      ],
      { initialEntries: ['/agent/conversation-1'] },
    )

    render(<RouterProvider router={router} />)

    const toggle = screen.getByRole('button', { name: '打开会话' })
    const sidebar = screen.getByRole('complementary', { name: '会话列表' })
    const timeline = screen.getByRole('region', { name: 'Agent 对话' })

    expect(toggle).toHaveAttribute('aria-controls', sidebar.id)
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(sidebar).toHaveClass('min-w-0', 'overflow-hidden')
    expect(timeline).toHaveClass('min-w-0', 'overflow-hidden')

    await user.click(toggle)
    expect(screen.getByRole('button', { name: '收起会话' })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
  })
})
