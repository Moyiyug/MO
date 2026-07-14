import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { AgentConversationView } from '@/features/agent/AgentConversationView'

import { AgentConversationRoute } from './AgentConversationRoute'

vi.mock('@/features/agent/AgentConversationView', () => ({
  AgentConversationView: vi.fn((props?: { conversationId: string }) => <p>{props?.conversationId}</p>),
}))

describe('AgentConversationRoute', () => {
  beforeEach(() => vi.mocked(AgentConversationView).mockClear())

  it('delegates a valid decoded parameter to the feature view', async () => {
    const router = createMemoryRouter([{ path: '/agent/:conversationId', Component: AgentConversationRoute }], {
      initialEntries: ['/agent/conversation%2F1'],
    })
    render(<RouterProvider router={router} />)

    expect(await screen.findByText('conversation/1')).toBeInTheDocument()
    expect(AgentConversationView).toHaveBeenCalledWith(
      expect.objectContaining({ conversationId: 'conversation/1' }),
      undefined,
    )
  })

  it('rejects a whitespace-only parameter before mounting the feature view', async () => {
    const router = createMemoryRouter([{
      path: '/agent/:conversationId',
      Component: AgentConversationRoute,
      errorElement: <p>无效会话地址</p>,
    }], { initialEntries: ['/agent/%20'] })
    render(<RouterProvider router={router} />)

    expect(await screen.findByText('无效会话地址')).toBeInTheDocument()
    expect(AgentConversationView).not.toHaveBeenCalled()
  })
})
