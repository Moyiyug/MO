import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { AgentConversationView } from '@/features/agent/AgentConversationView'

import { useConversation } from '@/api/conversations'
import { AgentConversationRoute } from './AgentConversationRoute'
import { ProposalConversationRoute } from './ProposalConversationRoute'
import { RouteErrorPage } from './RouteErrorPage'
import { MOError } from '@/api/client'

vi.mock('@/features/agent/AgentConversationView', () => ({
  AgentConversationView: vi.fn((props?: { conversationId: string }) => <p>{props?.conversationId}</p>),
}))

vi.mock('@/api/conversations', () => ({ useConversation: vi.fn() }))

describe('AgentConversationRoute', () => {
  beforeEach(() => {
    vi.mocked(AgentConversationView).mockClear()
    vi.mocked(useConversation).mockReturnValue({ data: { kind: 'notebook' } } as ReturnType<typeof useConversation>)
  })

  it('replaces a trusted legacy proposal URL and preserves search, hash and browser history', async () => {
    vi.mocked(useConversation).mockReturnValue({ data: { kind: 'proposal' } } as ReturnType<typeof useConversation>)
    const router = createMemoryRouter([
      { path: '/proposals', element: <p>开题首页</p> },
      { path: '/agent/:conversationId', Component: AgentConversationRoute },
      { path: '/proposals/:conversationId', element: <p>规范开题</p> },
    ], { initialEntries: ['/proposals', '/agent/c1?mode=read#notes'] })
    render(<RouterProvider router={router} />)
    expect(await screen.findByText('规范开题')).toBeInTheDocument()
    expect(router.state.location).toMatchObject({ pathname: '/proposals/c1', search: '?mode=read', hash: '#notes' })
    expect(router.state.historyAction).toBe('REPLACE')
    expect(AgentConversationView).not.toHaveBeenCalled()
    await act(() => router.navigate(-1))
    await waitFor(() => expect(screen.getByText('开题首页')).toBeInTheDocument())
    await act(() => router.navigate(1))
    expect(screen.getByText('规范开题')).toBeInTheDocument()
  })

  it('delegates a valid decoded parameter to the feature view', async () => {
    const router = createMemoryRouter([{ path: '/agent/:conversationId', Component: AgentConversationRoute }], {
      initialEntries: ['/agent/conversation%2F1'],
    })
    render(<RouterProvider router={router} />)

    expect(await screen.findByText('conversation/1')).toBeInTheDocument()
    expect(useConversation).toHaveBeenCalledWith('conversation/1', { refetchOnMount: 'always' })
    expect(AgentConversationView).toHaveBeenCalledWith(
      expect.objectContaining({ conversationId: 'conversation/1' }),
      undefined,
    )
  })

  it('replaces a wrong proposal URL with the canonical notebook URL', async () => {
    const router = createMemoryRouter([
      { path: '/agent/:conversationId', Component: AgentConversationRoute },
      { path: '/proposals/:conversationId', Component: ProposalConversationRoute },
    ], { initialEntries: ['/proposals/notebook?mode=read#notes'] })
    render(<RouterProvider router={router} />)
    expect(await screen.findByText('notebook')).toBeInTheDocument()
    expect(router.state.location).toMatchObject({ pathname: '/agent/notebook', search: '?mode=read', hash: '#notes' })
    expect(router.state.historyAction).toBe('REPLACE')
    expect(AgentConversationView).toHaveBeenCalledTimes(1)
  })

  it.each([[404, '没有找到这个页面'], [403, '无法访问此页面'], [401, '无法访问此页面']] as const)('shows a safe %s without guessing the object kind', async (status, title) => {
    vi.mocked(useConversation).mockReturnValue({ isError: true, data: undefined, error: new MOError(status, 'private', 'private') } as unknown as ReturnType<typeof useConversation>)
    const router = createMemoryRouter([
      { path: '/proposals/:conversationId', Component: ProposalConversationRoute, errorElement: <RouteErrorPage /> },
    ], { initialEntries: ['/proposals/missing'] })
    render(<RouterProvider router={router} />)
    expect(await screen.findByRole('heading', { name: title })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/proposals/missing')
    expect(AgentConversationView).not.toHaveBeenCalled()
  })

  it.each([new MOError(503, 'private', 'private'), new Error('private')])('allows retrying an initial transient failure before mounting the feature view', async (error) => {
    const refetch = vi.fn()
    vi.mocked(useConversation).mockImplementation(function useRetryableConversation() {
      const [recovered, setRecovered] = useState(false)
      return (recovered ? { data: { kind: 'notebook' } } : {
        isError: true,
        error,
        refetch: () => {
          refetch()
          setRecovered(true)
        },
      }) as unknown as ReturnType<typeof useConversation>
    })
    const router = createMemoryRouter([
      { path: '/agent/:conversationId', Component: AgentConversationRoute, errorElement: <RouteErrorPage /> },
    ], { initialEntries: ['/agent/c1'] })
    render(<RouterProvider router={router} />)
    expect(await screen.findByRole('alert')).not.toHaveTextContent('private')
    expect(AgentConversationView).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: /重试/ }))
    expect(refetch).toHaveBeenCalledOnce()
    expect(await screen.findByText('c1')).toBeInTheDocument()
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
