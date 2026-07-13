import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  useCreateConversation,
  useSubmitConversationMessage,
} from '@/api/conversations'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import { useAgentUiStore } from '@/stores/agentUiStore'

import { AgentComposer } from './AgentComposer'

vi.mock('@/api/conversations', () => ({
  useCreateConversation: vi.fn(),
  useSubmitConversationMessage: vi.fn(),
}))

vi.mock('@/lib/idempotencyKey', () => ({
  createIdempotencyKey: vi.fn(),
}))

const createMutateAsync = vi.fn()
const submitMutateAsync = vi.fn()

function LocationProbe() {
  return <output aria-label="current route">{useLocation().pathname}</output>
}

function renderComposer(
  props: React.ComponentProps<typeof AgentComposer> = {},
  initialEntry = '/agent/conversation-1',
) {
  render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Routes>
        <Route
          path="*"
          element={
            <>
              <AgentComposer {...props} />
              <LocationProbe />
            </>
          }
        />
      </Routes>
    </MemoryRouter>,
  )
}

describe('AgentComposer', () => {
  beforeEach(() => {
    useAgentUiStore.setState({ drafts: {}, sidebarOpen: false, contextDrawer: null })
    createMutateAsync.mockReset()
    submitMutateAsync.mockReset()
    vi.mocked(createIdempotencyKey).mockReset()
    vi.mocked(createIdempotencyKey).mockReturnValue('message:uuid-1')
    vi.mocked(useCreateConversation).mockReturnValue({
      mutateAsync: createMutateAsync,
      isPending: false,
      error: null,
    } as never)
    vi.mocked(useSubmitConversationMessage).mockReturnValue({
      mutateAsync: submitMutateAsync,
      isPending: false,
      error: null,
    } as never)
  })

  it('submits once with one idempotency key and clears only after acceptance', async () => {
    const user = userEvent.setup()
    let acceptMessage: ((value: unknown) => void) | undefined
    submitMutateAsync.mockReturnValue(
      new Promise((resolve) => {
        acceptMessage = resolve
      }),
    )
    renderComposer({ conversationId: 'conversation-1' })

    const textbox = screen.getByRole('textbox', { name: '发送给 Agent' })
    await user.type(textbox, '  Compare retrieval methods  ')
    await user.dblClick(screen.getByRole('button', { name: '发送消息' }))

    expect(createIdempotencyKey).toHaveBeenCalledTimes(1)
    expect(createIdempotencyKey).toHaveBeenCalledWith('message')
    expect(submitMutateAsync).toHaveBeenCalledTimes(1)
    expect(submitMutateAsync).toHaveBeenCalledWith({
      conversationId: 'conversation-1',
      payload: {
        content: 'Compare retrieval methods',
        idempotency_key: 'message:uuid-1',
      },
    })
    expect(textbox).toHaveValue('  Compare retrieval methods  ')

    acceptMessage?.({
      conversation_id: 'conversation-1',
      message_id: 'message-1',
      turn_id: 'turn-1',
      status: 'accepted',
    })

    await waitFor(() => expect(textbox).toHaveValue(''))
  })

  it('creates a conversation on /agent/new, then navigates to the accepted conversation', async () => {
    const user = userEvent.setup()
    createMutateAsync.mockResolvedValue({ id: 'conversation /1' })
    submitMutateAsync.mockResolvedValue({
      conversation_id: 'conversation /1',
      message_id: 'message-1',
      turn_id: 'turn-1',
      status: 'accepted',
    })
    renderComposer({}, '/agent/new')

    await user.type(screen.getByRole('textbox', { name: '发送给 Agent' }), 'New question')
    await user.click(screen.getByRole('button', { name: '发送消息' }))

    await waitFor(() => {
      expect(screen.getByRole('status', { name: 'current route' })).toHaveTextContent(
        '/agent/conversation%20%2F1',
      )
    })
    expect(createMutateAsync).toHaveBeenCalledTimes(1)
    expect(submitMutateAsync).toHaveBeenCalledWith({
      conversationId: 'conversation /1',
      payload: {
        content: 'New question',
        idempotency_key: 'message:uuid-1',
      },
    })
    expect(createIdempotencyKey).toHaveBeenCalledTimes(1)
  })

  it('disables submission while a turn is active or the conversation is archived', () => {
    const { unmount } = render(
      <MemoryRouter>
        <AgentComposer conversationId="conversation-1" activeTurn />
      </MemoryRouter>,
    )

    expect(screen.getByRole('textbox', { name: '发送给 Agent' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '发送消息' })).toBeDisabled()
    unmount()

    render(
      <MemoryRouter>
        <AgentComposer conversationId="conversation-1" archived />
      </MemoryRouter>,
    )
    expect(screen.getByRole('textbox', { name: '发送给 Agent' })).toBeDisabled()
    expect(screen.getByText('此会话已归档，不能继续发送消息。')).toBeInTheDocument()
  })

  it('keeps Shift+Enter for a newline and submits plain Enter once', async () => {
    const user = userEvent.setup()
    submitMutateAsync.mockResolvedValue({
      conversation_id: 'conversation-1',
      message_id: 'message-1',
      turn_id: 'turn-1',
      status: 'accepted',
    })
    renderComposer({ conversationId: 'conversation-1' })

    const textbox = screen.getByRole('textbox', { name: '发送给 Agent' })
    await user.type(textbox, 'Line one{shift>}{enter}{/shift}Line two')
    expect(submitMutateAsync).not.toHaveBeenCalled()
    await user.type(textbox, '{enter}')

    await waitFor(() => expect(submitMutateAsync).toHaveBeenCalledTimes(1))
    expect(submitMutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        payload: expect.objectContaining({ content: 'Line one\nLine two' }),
      }),
    )
  })
})
