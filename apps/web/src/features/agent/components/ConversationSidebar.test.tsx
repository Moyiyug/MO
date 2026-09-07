import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  useArchiveConversation,
  useConversations,
} from '@/api/conversations'
import { isApiConfigured } from '@/api/client'
import type { Conversation } from '@/types/agent'

import { ConversationSidebar } from './ConversationSidebar'

vi.mock('@/api/conversations', () => ({
  useArchiveConversation: vi.fn(),
  useConversations: vi.fn(),
}))

vi.mock('@/api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/api/client')>()),
  isApiConfigured: vi.fn(() => true),
}))

const liveConversation: Conversation = {
  id: 'live /1',
  title: 'Active research',
  status: 'idle',
  last_message_seq: 3,
  last_event_seq: 5,
  active_turn_id: null,
  created_at: '2026-07-13T00:00:00Z',
  updated_at: '2026-07-13T01:00:00Z',
  archived_at: null,
}

const archivedConversation: Conversation = {
  ...liveConversation,
  id: 'archived-1',
  title: 'Archived research',
  status: 'archived',
  archived_at: '2026-07-13T02:00:00Z',
}

const archiveMutateAsync = vi.fn()

describe('ConversationSidebar', () => {
  beforeEach(() => {
    archiveMutateAsync.mockReset()
    archiveMutateAsync.mockResolvedValue(undefined)
    vi.mocked(useArchiveConversation).mockReturnValue({
      mutateAsync: archiveMutateAsync,
      isPending: false,
    } as never)
    vi.mocked(useConversations).mockReturnValue({
      data: {
        items: [liveConversation, archivedConversation],
        next_cursor: '20',
      },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
      isFetching: false,
    } as never)
  })

  it('links active conversations but never makes archived conversations selectable', () => {
    render(
      <MemoryRouter>
        <ConversationSidebar />
      </MemoryRouter>,
    )

    expect(screen.getByRole('link', { name: /Active research/ })).toHaveAttribute(
      'href',
      '/agent/live%20%2F1',
    )
    expect(screen.queryByRole('link', { name: /Archived research/ })).not.toBeInTheDocument()
    expect(screen.getByText('Archived research').closest('[aria-disabled="true"]')).toBeInTheDocument()
  })

  it('renders indexed activity and marks the routed conversation as current', () => {
    render(
      <MemoryRouter initialEntries={['/agent/live%20%2F1']}>
        <Routes>
          <Route path="/agent/:conversationId" element={<ConversationSidebar />} />
        </Routes>
      </MemoryRouter>,
    )

    expect(screen.getByText('C-01')).toBeInTheDocument()
    const activeLink = screen.getByRole('link', { name: /Active research/ })
    expect(within(activeLink).getByText('3 条消息')).toBeInTheDocument()
    expect(activeLink).toHaveAttribute(
      'aria-current',
      'page',
    )
  })

  it('shows one connection status without fake conversation rows while loading', () => {
    vi.mocked(useConversations).mockReturnValue({
      data: undefined,
      isLoading: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
      isFetching: true,
    } as never)

    render(<MemoryRouter><ConversationSidebar /></MemoryRouter>)

    expect(
      screen.getByRole('status', { name: '正在连接会话服务' }),
    ).toBeInTheDocument()
    expect(screen.queryByTestId('conversation-skeleton')).not.toBeInTheDocument()
    expect(screen.queryByText('C-01')).not.toBeInTheDocument()
  })

  it('shows a safe service diagnostic with retry for a configured transport failure', () => {
    vi.mocked(useConversations).mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      error: new TypeError('Failed to fetch http://private.example'),
      refetch: vi.fn(),
      isFetching: false,
    } as never)

    render(<MemoryRouter><ConversationSidebar /></MemoryRouter>)

    expect(screen.getByRole('alert')).toHaveTextContent('Agent 服务未连接')
    expect(screen.getByRole('button', { name: '重新连接' })).toBeInTheDocument()
    expect(screen.getByRole('alert')).not.toHaveTextContent('private.example')
  })

  it('shows configuration guidance without retry when the API is not configured', () => {
    vi.mocked(isApiConfigured).mockReturnValueOnce(false)
    vi.mocked(useConversations).mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
      error: new TypeError('Failed to fetch'),
      refetch: vi.fn(),
      isFetching: false,
    } as never)

    render(<MemoryRouter><ConversationSidebar /></MemoryRouter>)

    expect(screen.getByRole('alert')).toHaveTextContent('Agent 服务尚未配置')
    expect(screen.queryByRole('button', { name: '重新连接' })).not.toBeInTheDocument()
  })

  it('requires explicit dialog confirmation before archiving', async () => {
    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <ConversationSidebar />
      </MemoryRouter>,
    )

    const row = screen.getByRole('listitem', { name: '会话：Active research' })
    await user.click(within(row).getByRole('button', { name: '归档 Active research' }))

    expect(archiveMutateAsync).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '确认归档' }))

    await waitFor(() => expect(archiveMutateAsync).toHaveBeenCalledWith('live /1'))
  })

  it('paginates with the server cursor without storing conversations locally', async () => {
    const user = userEvent.setup()
    render(
      <MemoryRouter>
        <ConversationSidebar />
      </MemoryRouter>,
    )

    expect(useConversations).toHaveBeenLastCalledWith({ limit: 20, cursor: null })
    await user.click(screen.getByRole('button', { name: '下一页' }))
    expect(useConversations).toHaveBeenLastCalledWith({ limit: 20, cursor: 20 })
    await user.click(screen.getByRole('button', { name: '上一页' }))
    expect(useConversations).toHaveBeenLastCalledWith({ limit: 20, cursor: null })
  })

  it('rejects equal or backward cursors and disables pagination while fetching', async () => {
    const user = userEvent.setup()
    vi.mocked(useConversations).mockImplementation((query = {}) => ({
      data: {
        items: [liveConversation],
        next_cursor: query.cursor === null ? '20' : '20',
      },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
      isFetching: query.cursor === null,
    }) as never)

    const { rerender } = render(
      <MemoryRouter>
        <ConversationSidebar />
      </MemoryRouter>,
    )

    expect(screen.getByRole('button', { name: '下一页' })).toBeDisabled()
    vi.mocked(useConversations).mockImplementation((query = {}) => ({
      data: {
        items: [liveConversation],
        next_cursor: query.cursor === null ? '20' : '20',
      },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
      isFetching: false,
    }) as never)
    rerender(
      <MemoryRouter>
        <ConversationSidebar />
      </MemoryRouter>,
    )
    await user.click(screen.getByRole('button', { name: '下一页' }))

    expect(useConversations).toHaveBeenLastCalledWith({ limit: 20, cursor: 20 })
    expect(screen.getByRole('button', { name: '下一页' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '上一页' })).not.toBeDisabled()
  })

  it('treats the initial null cursor as offset zero', () => {
    vi.mocked(useConversations).mockReturnValue({
      data: {
        items: [liveConversation],
        next_cursor: '0',
      },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
      isFetching: false,
    } as never)

    render(
      <MemoryRouter>
        <ConversationSidebar />
      </MemoryRouter>,
    )

    expect(screen.getByRole('button', { name: '下一页' })).toBeDisabled()
  })
})
