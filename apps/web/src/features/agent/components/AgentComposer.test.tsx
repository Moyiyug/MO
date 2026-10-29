import { act, render, screen, waitFor } from '@testing-library/react'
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
    useAgentUiStore.setState({
      drafts: {},
      handoffs: {},
      sidebarOpen: false,
      contextDrawer: null,
    })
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
        preferred_skill_id: null,
        bound_task_id: null,
      },
    })
    expect(textbox).toHaveValue('  Compare retrieval methods  ')
    expect(textbox).toBeDisabled()

    acceptMessage?.({
      conversation_id: 'conversation-1',
      message_id: 'message-1',
      turn_id: 'turn-1',
      status: 'accepted',
    })

    await waitFor(() => expect(textbox).toHaveValue(''))
  })

  it('preserves a newer draft that appears while an accepted request is pending', async () => {
    const user = userEvent.setup()
    let acceptMessage: ((value: unknown) => void) | undefined
    submitMutateAsync.mockReturnValue(
      new Promise((resolve) => {
        acceptMessage = resolve
      }),
    )
    renderComposer({ conversationId: 'conversation-1' })

    const textbox = screen.getByRole('textbox', { name: '发送给 Agent' })
    await user.type(textbox, 'Draft A')
    await user.click(screen.getByRole('button', { name: '发送消息' }))
    expect(textbox).toBeDisabled()

    act(() => {
      useAgentUiStore.getState().setDraft('conversation-1', 'Draft B')
    })
    expect(textbox).toHaveValue('Draft B')
    acceptMessage?.({
      conversation_id: 'conversation-1',
      message_id: 'message-1',
      turn_id: 'turn-1',
      status: 'accepted',
    })

    await waitFor(() => expect(textbox).not.toBeDisabled())
    expect(textbox).toHaveValue('Draft B')
  })

  it('preserves a raw draft change even when its normalized content is unchanged', async () => {
    const user = userEvent.setup()
    let acceptMessage: ((value: unknown) => void) | undefined
    submitMutateAsync.mockReturnValue(
      new Promise((resolve) => {
        acceptMessage = resolve
      }),
    )
    renderComposer({ conversationId: 'conversation-1' })

    const textbox = screen.getByRole('textbox', { name: '发送给 Agent' })
    await user.type(textbox, 'A')
    await user.click(screen.getByRole('button', { name: '发送消息' }))
    act(() => {
      useAgentUiStore.getState().setDraft('conversation-1', ' A ')
    })
    acceptMessage?.({
      conversation_id: 'conversation-1',
      message_id: 'message-1',
      turn_id: 'turn-1',
      status: 'accepted',
    })

    await waitFor(() => expect(textbox).not.toBeDisabled())
    expect(textbox).toHaveValue(' A ')
  })

  it('reuses the message key when retrying the same draft after an ambiguous response loss', async () => {
    const user = userEvent.setup()
    submitMutateAsync
      .mockRejectedValueOnce(new Error('response lost'))
      .mockResolvedValueOnce({
        conversation_id: 'conversation-1',
        message_id: 'message-1',
        turn_id: 'turn-1',
        status: 'accepted',
      })
    renderComposer({ conversationId: 'conversation-1' })

    await user.type(screen.getByRole('textbox', { name: '发送给 Agent' }), 'Retry me')
    await user.click(screen.getByRole('button', { name: '发送消息' }))
    await screen.findByRole('alert')
    await user.click(screen.getByRole('button', { name: '发送消息' }))

    await waitFor(() => expect(submitMutateAsync).toHaveBeenCalledTimes(2))
    expect(createIdempotencyKey).toHaveBeenCalledTimes(1)
    expect(submitMutateAsync.mock.calls[0][0].payload.idempotency_key).toBe(
      'message:uuid-1',
    )
    expect(submitMutateAsync.mock.calls[1][0].payload.idempotency_key).toBe(
      'message:uuid-1',
    )
  })

  it('reuses a successfully created conversation when the first message response is lost', async () => {
    const user = userEvent.setup()
    createMutateAsync.mockResolvedValue({ id: 'created-conversation' })
    submitMutateAsync
      .mockRejectedValueOnce(new Error('response lost'))
      .mockResolvedValueOnce({
        conversation_id: 'created-conversation',
        message_id: 'message-1',
        turn_id: 'turn-1',
        status: 'accepted',
      })
    renderComposer({}, '/agent/new')

    await user.type(screen.getByRole('textbox', { name: '发送给 Agent' }), 'Create once')
    await user.click(screen.getByRole('button', { name: '发送消息' }))
    await screen.findByRole('alert')
    await user.click(screen.getByRole('button', { name: '发送消息' }))

    await waitFor(() => expect(submitMutateAsync).toHaveBeenCalledTimes(2))
    expect(createMutateAsync).toHaveBeenCalledTimes(1)
    expect(createIdempotencyKey).toHaveBeenCalledTimes(1)
    expect(submitMutateAsync.mock.calls[1][0]).toEqual({
      conversationId: 'created-conversation',
      payload: {
        content: 'Create once',
        idempotency_key: 'message:uuid-1',
        preferred_skill_id: null,
        bound_task_id: null,
      },
    })
  })

  it('creates a new idempotency key after the failed draft materially changes', async () => {
    const user = userEvent.setup()
    vi.mocked(createIdempotencyKey)
      .mockReturnValueOnce('message:uuid-1')
      .mockReturnValueOnce('message:uuid-2')
    submitMutateAsync
      .mockRejectedValueOnce(new Error('response lost'))
      .mockResolvedValueOnce({
        conversation_id: 'conversation-1',
        message_id: 'message-2',
        turn_id: 'turn-2',
        status: 'accepted',
      })
    renderComposer({ conversationId: 'conversation-1' })

    const textbox = screen.getByRole('textbox', { name: '发送给 Agent' })
    await user.type(textbox, 'Draft A')
    await user.click(screen.getByRole('button', { name: '发送消息' }))
    await screen.findByRole('alert')
    await user.clear(textbox)
    await user.type(textbox, 'Draft B')
    await user.click(screen.getByRole('button', { name: '发送消息' }))

    await waitFor(() => expect(submitMutateAsync).toHaveBeenCalledTimes(2))
    expect(createIdempotencyKey).toHaveBeenCalledTimes(2)
    expect(submitMutateAsync.mock.calls[1][0].payload).toEqual({
      content: 'Draft B',
      idempotency_key: 'message:uuid-2',
      preferred_skill_id: null,
      bound_task_id: null,
    })
  })

  it('does not reuse a failed submission identity in another conversation', async () => {
    const user = userEvent.setup()
    vi.mocked(createIdempotencyKey)
      .mockReturnValueOnce('message:uuid-1')
      .mockReturnValueOnce('message:uuid-2')
    submitMutateAsync
      .mockRejectedValueOnce(new Error('response lost'))
      .mockResolvedValueOnce({
        conversation_id: 'conversation-2',
        message_id: 'message-2',
        turn_id: 'turn-2',
        status: 'accepted',
      })

    const { rerender } = render(
      <MemoryRouter>
        <AgentComposer conversationId="conversation-1" />
      </MemoryRouter>,
    )
    await user.type(screen.getByRole('textbox', { name: '发送给 Agent' }), 'Same text')
    await user.click(screen.getByRole('button', { name: '发送消息' }))
    await screen.findByRole('alert')

    rerender(
      <MemoryRouter>
        <AgentComposer conversationId="conversation-2" />
      </MemoryRouter>,
    )
    await user.type(screen.getByRole('textbox', { name: '发送给 Agent' }), 'Same text')
    await user.click(screen.getByRole('button', { name: '发送消息' }))

    await waitFor(() => expect(submitMutateAsync).toHaveBeenCalledTimes(2))
    expect(createIdempotencyKey).toHaveBeenCalledTimes(2)
    expect(submitMutateAsync.mock.calls[1][0]).toEqual({
      conversationId: 'conversation-2',
      payload: {
        content: 'Same text',
        idempotency_key: 'message:uuid-2',
        preferred_skill_id: null,
        bound_task_id: null,
      },
    })
  })

  it('navigates after conversation creation while message acceptance is still pending', async () => {
    const user = userEvent.setup()
    createMutateAsync.mockResolvedValue({ id: 'conversation /1' })
    submitMutateAsync.mockReturnValue(new Promise(() => undefined))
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
        preferred_skill_id: null,
        bound_task_id: null,
      },
    })
    expect(createIdempotencyKey).toHaveBeenCalledTimes(1)
    expect(useAgentUiStore.getState().handoffs['conversation /1']).toEqual({
      conversationId: 'conversation /1',
      content: 'New question',
      idempotencyKey: 'message:uuid-1',
      status: 'submitting',
      preferredSkillId: null,
      boundTaskId: null,
    })
  })

  it('announces progress while a new conversation is being created', async () => {
    const user = userEvent.setup()
    createMutateAsync.mockReturnValue(new Promise(() => undefined))
    renderComposer({}, '/agent/new')

    await user.type(
      screen.getByRole('textbox', { name: '发送给 Agent' }),
      'New question',
    )
    await user.click(screen.getByRole('button', { name: '发送消息' }))

    expect(
      await screen.findByRole('status', { name: '正在创建会话' }),
    ).toHaveTextContent('正在创建会话')
    expect(screen.getByRole('button', { name: '发送消息' })).toBeDisabled()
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

  it('keeps the draft and does not send while a settings save is unresolved', async () => {
    const user = userEvent.setup()
    renderComposer({ conversationId: 'conversation-1', sendBlocked: true })
    const box = screen.getByRole('textbox', { name: '发送给 Agent' })
    await user.type(box, '下一轮再问')
    expect(screen.getByRole('button', { name: '发送消息' })).toBeDisabled()
    expect(screen.getByText('设置还在保存或结果待确认，先不开始新的一轮。')).toBeInTheDocument()
    await user.type(box, '{Enter}')
    expect(submitMutateAsync).not.toHaveBeenCalled()
    expect(box).toHaveValue('下一轮再问')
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

  it('runs a handled slash command locally instead of sending it', async () => {
    const user = userEvent.setup()
    const onSlashCommand = vi.fn((text: string) => text === '/compact')
    renderComposer({ conversationId: 'conversation-1', onSlashCommand })
    const textbox = screen.getByRole('textbox', { name: '发送给 Agent' })
    await user.type(textbox, '/compact')
    await user.click(screen.getByRole('button', { name: '发送消息' }))
    expect(onSlashCommand).toHaveBeenCalledWith('/compact')
    expect(submitMutateAsync).not.toHaveBeenCalled()
    expect(textbox).toHaveValue('')
    await user.type(textbox, '/other')
    await user.click(screen.getByRole('button', { name: '发送消息' }))
    await waitFor(() => expect(submitMutateAsync).toHaveBeenCalledTimes(1))
  })
})
