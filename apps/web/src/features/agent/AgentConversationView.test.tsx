import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  fetchConversationMessages,
  useConversation,
  useDecideConversationApproval,
  useSubmitConversationMessage,
} from '@/api/conversations'
import { useConversationStream } from '@/features/agent/stream/useConversationStream'
import { useAgentUiStore } from '@/stores/agentUiStore'
import type { Conversation, ConversationEvent, ConversationMessage } from '@/types/agent'

import { AgentConversationView } from './AgentConversationView'

vi.mock('@/api/conversations', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/conversations')>()
  return {
    ...actual,
    fetchConversationMessages: vi.fn(),
    useConversation: vi.fn(),
    useDecideConversationApproval: vi.fn(),
    useSubmitConversationMessage: vi.fn(),
  }
})

vi.mock('@/features/agent/stream/useConversationStream', () => ({
  useConversationStream: vi.fn(),
}))

const conversation: Conversation = {
  id: 'conversation-1',
  title: 'Agent 路由研究',
  status: 'idle',
  last_message_seq: 2,
  last_event_seq: 2,
  active_turn_id: null,
  created_at: '2026-07-13T00:00:00Z',
  updated_at: '2026-07-13T00:00:01Z',
  archived_at: null,
}

const messages: ConversationMessage[] = [
  {
    id: 'message-user', conversation_id: conversation.id, seq: 1, role: 'user',
    content: '比较两个 Agent 框架', turn_id: 'turn-1', tool_call_id: null,
    task_id: null, evidence_ids: [], idempotency_key: 'key-1',
    input_fingerprint: null, created_at: '2026-07-13T00:00:00Z',
  },
  {
    id: 'message-assistant', conversation_id: conversation.id, seq: 2, role: 'assistant',
    content: '已建立研究任务。', turn_id: 'turn-1', tool_call_id: null,
    task_id: 'task/1', evidence_ids: ['evidence/1'], idempotency_key: null,
    input_fingerprint: null, created_at: '2026-07-13T00:00:01Z',
  },
]

const waitingEvent: ConversationEvent = {
  id: 'event-3', conversation_id: conversation.id, seq: 3,
  event_type: 'waiting_user', created_at: '2026-07-13T00:00:02Z',
  payload: {
    approval_id: 'approval-1',
    reason: '需要访问受控能力',
    impact: '可能推进固定研究任务',
    required_action: '请选择批准或拒绝',
  },
}

const emptyStream = {
  lastSeq: 0,
  draftByTurn: {},
  toolEvents: {},
  approvalEvents: {},
  connection: 'open' as const,
  lifecycle: { phase: 'idle' as const, seq: 0, statusSeq: 0 },
  failure: null,
}

function renderView() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  const ui = () => (
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <AgentConversationView conversationId={conversation.id} />
      </MemoryRouter>
    </QueryClientProvider>
  )
  const rendered = render(ui())
  return { ...rendered, rerenderView: () => rendered.rerender(ui()) }
}

describe('AgentConversationView', () => {
  beforeEach(() => {
    useAgentUiStore.setState({
      drafts: {},
      handoffs: {},
      contextDrawer: null,
      sidebarOpen: false,
    })
    vi.mocked(useConversation).mockReturnValue({
      data: conversation, isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(fetchConversationMessages).mockResolvedValue({ items: messages, next_cursor: null })
    vi.mocked(useConversationStream).mockReturnValue(emptyStream)
    vi.mocked(useDecideConversationApproval).mockReturnValue({
      mutateAsync: vi.fn(), isPending: false,
    } as never)
    vi.mocked(useSubmitConversationMessage).mockReturnValue({
      mutateAsync: vi.fn(), isPending: false,
    } as never)
  })

  it('announces only a reconciled completion without replacing the live region', async () => {
    const view = renderView()
    await screen.findByText('已建立研究任务。')
    const notice = screen.getByRole('status', { name: '回复进度' })
    expect(notice).toBeEmptyDOMElement()

    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      draftByTurn: { 'turn-2': '回复草稿' },
      lifecycle: { phase: 'active', seq: 3, statusSeq: 0 },
    })
    view.rerenderView()
    expect(screen.getByText('回复草稿')).toBeInTheDocument()
    expect(notice).toBeEmptyDOMElement()

    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lifecycle: { phase: 'failed', seq: 4, statusSeq: 4 },
    })
    view.rerenderView()
    expect(notice).toBeEmptyDOMElement()

    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lifecycle: { phase: 'terminal', seq: 6, statusSeq: 6 },
      completedMessageId: 'message-2',
    })
    view.rerenderView()
    expect(notice).toHaveTextContent('回复已完成。')
    const completion = notice.firstChild
    view.rerenderView()
    expect(notice.firstChild).toBe(completion)
  })

  it('keeps persisted messages visible when refreshing the cached conversation fails', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: conversation, isError: true, error: new Error('unavailable'), refetch: vi.fn(),
    } as never)
    renderView()
    expect(await screen.findByText('已建立研究任务。')).toBeInTheDocument()
  })

  it('renders persisted history once, suppresses a reconciled delta, and uses canonical resource links', async () => {
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      draftByTurn: { 'turn-1': '不应重复出现', 'turn-2': '正在补充' },
    })
    renderView()

    expect(await screen.findByText('已建立研究任务。')).toBeInTheDocument()
    expect(screen.queryByText('不应重复出现')).not.toBeInTheDocument()
    expect(screen.getByText('正在补充')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '打开研究任务' })).toHaveAttribute(
      'href', '/tasks/task%2F1',
    )
    expect(screen.getByRole('button', { name: '查看证据 E01' })).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('workflow graph')
  })

  it('shows the first question and submission status immediately after navigation', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'idle', last_message_seq: 0, last_event_seq: 0 },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(fetchConversationMessages).mockResolvedValue({ items: [], next_cursor: null })
    useAgentUiStore.getState().beginHandoff({
      conversationId: conversation.id,
      content: '先比较证据链完整性',
      idempotencyKey: 'message:handoff-1',
      status: 'submitting',
    })

    renderView()

    expect(await screen.findByText('先比较证据链完整性')).toBeInTheDocument()
    expect(
      screen.getByRole('status', { name: '正在提交研究请求' }),
    ).toBeInTheDocument()
  })

  it('shows visible processing feedback before the first assistant delta arrives', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: {
        ...conversation,
        status: 'responding',
        active_turn_id: 'turn-processing',
        last_message_seq: 1,
      },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(fetchConversationMessages).mockResolvedValue({
      items: [messages[0]],
      next_cursor: null,
    })

    renderView()

    expect(
      await screen.findByRole('status', { name: 'Agent 正在处理请求' }),
    ).toBeInTheDocument()
  })

  it('removes a reconciled handoff without duplicating the persisted user message', async () => {
    useAgentUiStore.getState().beginHandoff({
      conversationId: conversation.id,
      content: '比较两个 Agent 框架',
      idempotencyKey: 'key-1',
      status: 'accepted',
    })

    renderView()

    expect(await screen.findAllByText('比较两个 Agent 框架')).toHaveLength(1)
    await waitFor(() => {
      expect(useAgentUiStore.getState().handoffs[conversation.id]).toBeUndefined()
    })
  })

  it('retries a failed handoff with the same message identity', async () => {
    const user = userEvent.setup()
    const mutateAsync = vi.fn().mockResolvedValue({
      conversation_id: conversation.id,
      message_id: 'message-retried',
      turn_id: 'turn-retried',
      status: 'accepted',
    })
    vi.mocked(useSubmitConversationMessage).mockReturnValue({
      mutateAsync,
      isPending: false,
    } as never)
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'idle', last_message_seq: 0, last_event_seq: 0 },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(fetchConversationMessages).mockResolvedValue({ items: [], next_cursor: null })
    useAgentUiStore.getState().beginHandoff({
      conversationId: conversation.id,
      content: '重试这个研究问题',
      idempotencyKey: 'message:handoff-retry',
      status: 'failed',
    })

    renderView()
    await user.click(await screen.findByRole('button', { name: '重新提交研究请求' }))

    expect(mutateAsync).toHaveBeenCalledWith({
      conversationId: conversation.id,
      payload: {
        content: '重试这个研究问题',
        idempotency_key: 'message:handoff-retry',
      },
    })
    await waitFor(() => {
      expect(useAgentUiStore.getState().handoffs[conversation.id]?.status).toBe('accepted')
    })
  })

  it('renders a real waiting payload as an actionable approval without inventing risk', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'waiting_user', active_turn_id: 'turn-2' },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      approvalEvents: { 'approval-1': waitingEvent },
      lifecycle: { phase: 'waiting', seq: 3, statusSeq: 3 },
    })
    renderView()

    expect(await screen.findByText('需要访问受控能力')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '批准' })).toBeInTheDocument()
    expect(screen.getByText('需审批')).toBeInTheDocument()
    expect(screen.getByLabelText('发送给 Agent')).toBeDisabled()
  })

  it('restores the typed approval and risk from conversation detail without SSE replay', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: {
        ...conversation,
        status: 'waiting_user',
        active_turn_id: 'turn-2',
        pending_approval: {
          id: 'approval-detail', tool_call_id: 'tool-detail', status: 'waiting_user',
          reason: '需要你的确认', impact: '批准后推进受控执行',
          required_action: '批准或拒绝', risk: 'high',
        },
      },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    renderView()

    expect(await screen.findAllByText('需要你的确认')).toHaveLength(2)
    expect(screen.getByText('高风险')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '批准' })).toBeInTheDocument()
  })

  it.each(['idle', 'failed', 'archived'] as const)(
    'hides replayed historical approvals when current conversation is %s',
    async (status) => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status, archived_at: status === 'archived' ? '2026-07-13T00:03:00Z' : null },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      approvalEvents: { 'approval-1': waitingEvent },
      lifecycle: { phase: 'terminal', seq: 4, statusSeq: 4 },
    })
    renderView()

    await screen.findByText('已建立研究任务。')
    expect(screen.queryByText('需要访问受控能力')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '批准' })).not.toBeInTheDocument()
  })

  it('renders only the newest waiting approval and preserves the server-confirmed result', async () => {
    const latestEvent = {
      ...waitingEvent,
      id: 'event-9',
      seq: 9,
      payload: { ...waitingEvent.payload, approval_id: 'approval-2', reason: '最新审批原因' },
    }
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'waiting_user', active_turn_id: 'turn-2' },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      approvalEvents: { 'approval-1': waitingEvent, 'approval-2': latestEvent },
      lifecycle: { phase: 'waiting', seq: 9, statusSeq: 9 },
    })
    vi.mocked(useDecideConversationApproval).mockReturnValue({
      mutateAsync: vi.fn().mockResolvedValue({ status: 'approved' }), isPending: false,
    } as never)
    renderView()

    expect(await screen.findByText('最新审批原因')).toBeInTheDocument()
    expect(screen.queryByText('需要访问受控能力')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '批准' }))
    expect(await screen.findByText('已批准')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '批准' })).not.toBeInTheDocument()
  })

  it('shows a newer waiting lifecycle over stale responding detail even when refetch rejects', async () => {
    const refetch = vi.fn().mockRejectedValue(new Error('offline'))
    const freshWaiting = { ...waitingEvent, seq: 12, id: 'event-12' }
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'responding', last_event_seq: 8 },
      isLoading: false, isError: false, error: null, refetch,
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lastSeq: 12,
      approvalEvents: { 'approval-1': freshWaiting },
      lifecycle: { phase: 'waiting', seq: 12, statusSeq: 12 },
    })
    renderView()

    expect(await screen.findByText('需要访问受控能力')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '批准' })).toBeInTheDocument()
    expect(screen.getByLabelText('发送给 Agent')).toBeDisabled()
    await waitFor(() => expect(refetch).toHaveBeenCalledOnce())
  })

  it('shows the authoritative waiting approval when event and detail sequences match', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'waiting_user', last_event_seq: 9 },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lastSeq: 9,
      approvalEvents: { 'approval-1': { ...waitingEvent, seq: 9 } },
      lifecycle: { phase: 'waiting', seq: 9, statusSeq: 9 },
    })
    renderView()

    expect(await screen.findByText('需要访问受控能力')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: '批准' })).toHaveLength(1)
    expect(screen.getByLabelText('发送给 Agent')).toBeDisabled()
  })

  it('never substitutes an older approval while the authoritative waiting event replays', async () => {
    const oldApproval = { ...waitingEvent, id: 'event-7', seq: 7 }
    const currentApproval = {
      ...waitingEvent,
      id: 'event-9',
      seq: 9,
      payload: { ...waitingEvent.payload, approval_id: 'approval-9', reason: '当前审批原因' },
    }
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'waiting_user', last_event_seq: 9 },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lastSeq: 8,
      approvalEvents: { 'approval-1': oldApproval },
      lifecycle: { phase: 'terminal', seq: 8, statusSeq: 8 },
    })
    const { rerenderView } = renderView()

    expect(await screen.findByRole('status', { name: '正在恢复审批信息…' })).toBeInTheDocument()
    expect(screen.queryByText('需要访问受控能力')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '批准' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '拒绝' })).not.toBeInTheDocument()

    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lastSeq: 9,
      approvalEvents: { 'approval-1': oldApproval, 'approval-9': currentApproval },
      lifecycle: { phase: 'waiting', seq: 9, statusSeq: 9 },
    })
    rerenderView()

    expect(await screen.findByText('当前审批原因')).toBeInTheDocument()
    expect(screen.queryByText('需要访问受控能力')).not.toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: '批准' })).toHaveLength(1)
    expect(screen.queryByRole('status', { name: '正在恢复审批信息…' })).not.toBeInTheDocument()
  })

  it('shows reconnecting and archived states and keeps the composer guarded by server status', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'archived', archived_at: '2026-07-13T00:03:00Z' },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({ ...emptyStream, connection: 'reconnecting' })
    renderView()

    expect(await screen.findByText('正在重新连接…')).toHaveAttribute('role', 'status')
    expect(screen.getByText('此笔记本已归档（只读）')).toBeInTheDocument()
    expect(screen.getByLabelText('发送给 Agent')).toBeDisabled()
  })

  it('keeps loading and failure states local and offers retry', async () => {
    const refetch = vi.fn()
    vi.mocked(useConversation).mockReturnValue({
      data: undefined, isLoading: false, isError: true, error: new Error('private stack'), refetch,
    } as never)
    renderView()

    expect(screen.getByRole('alert')).toHaveTextContent('笔记本暂时无法加载')
    expect(document.body).not.toHaveTextContent('private stack')
    await userEvent.click(screen.getByRole('button', { name: '重试加载会话' }))
    expect(refetch).toHaveBeenCalledOnce()
  })

  it('redacts an unsafe conversation title through the Task 5 display boundary', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, title: 'read /private/workspace token=secret-value' },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    renderView()

    expect(await screen.findByRole('heading', { name: '笔记本名称无法安全显示' })).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('/private/workspace')
    expect(document.body).not.toHaveTextContent('secret-value')
  })

  it.each([null, '', '   '])('uses the unnamed title for null or blank value %s', async (title) => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, title }, isLoading: false, isError: false,
      error: null, refetch: vi.fn(),
    } as never)
    renderView()

    expect(await screen.findByRole('heading', { name: '未命名笔记本' })).toBeInTheDocument()
    expect(screen.queryByText('笔记本名称无法安全显示')).not.toBeInTheDocument()
  })

  it('opens a long conversation on its newest page and loads older history backwards', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, last_message_seq: 250 }, isLoading: false,
      isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(fetchConversationMessages)
      .mockResolvedValueOnce({ items: [{ ...messages[1], id: 'message-250', seq: 250, turn_id: 'turn-9', content: '最新记录' }], next_cursor: null })
      .mockResolvedValueOnce({ items: messages, next_cursor: '200' })
    renderView()

    expect(await screen.findByText('最新记录')).toBeInTheDocument()
    expect(fetchConversationMessages).toHaveBeenCalledWith(conversation.id, {
      limit: 200,
      cursor: 200,
    })
    await userEvent.click(screen.getByRole('button', { name: '加载更早消息' }))
    expect(await screen.findByText('已建立研究任务。')).toBeInTheDocument()
    expect(fetchConversationMessages).toHaveBeenLastCalledWith(conversation.id, {
      limit: 200,
      cursor: 0,
    })
  })

  it.each(['200', '100'])(
    'stops pagination when the server returns repeated or backward cursor %s',
    async (unsafeCursor) => {
      vi.mocked(fetchConversationMessages)
        .mockResolvedValueOnce({ items: messages, next_cursor: '200' })
        .mockResolvedValueOnce({
          items: [{ ...messages[1], id: 'message-201', seq: 201, content: '后续记录' }],
          next_cursor: unsafeCursor,
        })
      renderView()

      await screen.findByText('已建立研究任务。')
      await userEvent.click(screen.getByRole('button', { name: '加载更多消息' }))
      expect(await screen.findByText('后续记录')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: '加载更多消息' })).not.toBeInTheDocument()
    },
  )

  it('stops pagination when next_cursor is not a safe offset', async () => {
    vi.mocked(fetchConversationMessages).mockResolvedValue({
      items: messages, next_cursor: 'not-an-offset',
    })
    renderView()

    await screen.findByText('已建立研究任务。')
    expect(screen.queryByRole('button', { name: '加载更多消息' })).not.toBeInTheDocument()
  })

  it('deduplicates overlapping message pages by stable message id', async () => {
    vi.mocked(fetchConversationMessages)
      .mockResolvedValueOnce({ items: messages, next_cursor: '200' })
      .mockResolvedValueOnce({
        items: [messages[1], { ...messages[1], id: 'message-201', seq: 201, turn_id: 'turn-9', content: '唯一后续记录' }],
        next_cursor: null,
      })
    renderView()

    await screen.findByText('已建立研究任务。')
    await userEvent.click(screen.getByRole('button', { name: '加载更多消息' }))
    await screen.findByText('唯一后续记录')
    expect(screen.getAllByText('已建立研究任务。')).toHaveLength(1)
  })

  it('does not clear a live draft merely because assistant.completed arrived', async () => {
    const refetch = vi.fn()
    vi.mocked(useConversation).mockReturnValue({
      data: conversation, isLoading: false, isError: false, error: null, refetch,
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lastSeq: 4,
      draftByTurn: { 'turn-2': '等待持久化确认' },
      lifecycle: { phase: 'terminal', seq: 4, statusSeq: 4 },
    })
    renderView()

    expect(await screen.findByText('等待持久化确认')).toBeInTheDocument()
    await waitFor(() => expect(fetchConversationMessages).toHaveBeenCalled())
    await waitFor(() => expect(refetch).toHaveBeenCalledOnce())
  })

  it('lets newer assistant delta activity lock idle detail without refetching', async () => {
    const refetch = vi.fn()
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'idle' }, isLoading: false, isError: false,
      error: null, refetch,
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lastSeq: 12,
      draftByTurn: { 'turn-2': '多个 delta' },
      lifecycle: { phase: 'active', seq: 12, statusSeq: 0 },
    })
    renderView()

    expect(await screen.findByText('多个 delta')).toBeInTheDocument()
    expect(refetch).not.toHaveBeenCalled()
    expect(screen.getByLabelText('发送给 Agent')).toBeDisabled()
  })

  it('lets terminal and failed SSE lifecycle override stale responding detail even when refetch rejects', async () => {
    const refetch = vi.fn().mockRejectedValue(new Error('offline'))
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'responding' }, isLoading: false, isError: false,
      error: null, refetch,
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lastSeq: 8,
      lifecycle: { phase: 'failed', seq: 8, statusSeq: 8 },
    })
    renderView()

    expect(await screen.findByText('本轮研究未能完成。')).toBeInTheDocument()
    expect(screen.getByLabelText('发送给 Agent')).not.toBeDisabled()
    await waitFor(() => expect(refetch).toHaveBeenCalledOnce())
  })

  it('unlocks stale responding detail on assistant completion and requests one status refetch', async () => {
    const refetch = vi.fn().mockResolvedValue({})
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'responding' }, isLoading: false, isError: false,
      error: null, refetch,
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lastSeq: 14,
      lifecycle: { phase: 'terminal', seq: 14, statusSeq: 14 },
    })
    renderView()

    await screen.findByText('已建立研究任务。')
    expect(screen.getByLabelText('发送给 Agent')).not.toBeDisabled()
    await waitFor(() => expect(refetch).toHaveBeenCalledOnce())
  })

  it.each(['terminal', 'failed'] as const)(
    'does not let an older replayed %s lifecycle unlock a newer responding detail',
    async (phase) => {
    const refetch = vi.fn()
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'responding', last_event_seq: 20 },
      isLoading: false, isError: false, error: null, refetch,
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lastSeq: 14,
      lifecycle: { phase, seq: 14, statusSeq: 14 },
    })
    renderView()

    await screen.findByText('已建立研究任务。')
    expect(screen.getByLabelText('发送给 Agent')).toBeDisabled()
    expect(refetch).not.toHaveBeenCalled()
  })

  it('keeps archived server detail authoritative over newer active SSE projection', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'archived', archived_at: '2026-07-13T00:03:00Z' },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      lastSeq: 11,
      lifecycle: { phase: 'active', seq: 11, statusSeq: 11 },
    })
    renderView()

    expect(await screen.findByText('此笔记本已归档（只读）')).toBeInTheDocument()
    expect(screen.getByLabelText('发送给 Agent')).toBeDisabled()
  })

  it('renders incomplete SSE tool events as safe generic records without forging a tool contract', async () => {
    const toolEvent: ConversationEvent = {
      id: 'event-tool', conversation_id: conversation.id, seq: 5,
      event_type: 'tool.running', created_at: '2026-07-13T00:00:04Z',
      payload: {
        tool_call_id: 'tool-call-1',
        arguments: { path: '/private/workspace', token: 'secret-token' },
      },
    }
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      toolEvents: { 'tool-call-1': toolEvent },
    })
    renderView()

    expect(await screen.findByRole('article', { name: '工具操作：受控研究能力' })).toBeInTheDocument()
    expect(screen.getByText('处理中')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('/private/workspace')
    expect(document.body).not.toHaveTextContent('secret-token')
  })

  it('suppresses a live tool card once the same tool_call_id is persisted', async () => {
    const persistedTool = {
      ...messages[1],
      id: 'message-tool',
      seq: 3,
      role: 'tool' as const,
      content: 'opaque result',
      tool_call_id: 'tool-call-1',
    }
    vi.mocked(fetchConversationMessages).mockResolvedValue({
      items: [...messages, persistedTool], next_cursor: null,
    })
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      toolEvents: {
        'tool-call-1': {
          id: 'event-tool', conversation_id: conversation.id, seq: 5,
          event_type: 'tool.running', payload: { tool_call_id: 'tool-call-1' },
          created_at: '2026-07-13T00:00:04Z',
        },
      },
    })
    renderView()

    await userEvent.click(await screen.findByRole('button', { name: /调用 1 项能力/ }))
    expect(await screen.findByRole('article', { name: '工具操作：研究能力记录' })).toBeInTheDocument()
    expect(screen.queryByRole('article', { name: '工具操作：受控研究能力' })).not.toBeInTheDocument()
  })

  it('renders typed persisted tool audit data instead of a generic recorded card', async () => {
    vi.mocked(fetchConversationMessages).mockResolvedValue({
      items: [{
        ...messages[1], id: 'message-tool', seq: 3, role: 'tool',
        content: '{"token":"must-not-render"}', tool_call_id: 'tool-call-typed',
        tool_presentation: {
          tool_call_id: 'tool-call-typed', skill_id: 'task-workflow', skill_version: '1',
          tool_name: 'task_manage.create_task', tool_version: '1', status: 'completed',
          task_id: 'task-1', evidence_ids: ['evidence-1'], latency_ms: 12, error_code: null,
          summary: '已创建处于计划阶段的研究任务。', next_action: '审阅并批准计划。',
        },
      }],
      next_cursor: null,
    })
    renderView()

    await userEvent.click(await screen.findByRole('button', { name: /调用 1 项能力/ }))
    expect(await screen.findByRole('article', { name: '工具操作：创建研究任务' })).toBeInTheDocument()
    expect(screen.getByText('已创建处于计划阶段的研究任务。')).toBeInTheDocument()
    expect(screen.getByText('下一步：审阅并批准计划。')).toBeInTheDocument()
    expect(screen.getByText('task-workflow')).toBeInTheDocument()
    expect(screen.getByText('已完成')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('must-not-render')
  })

  it('uses the safe failure envelope and never suggests retry for ambiguous effects', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: {
        ...conversation,
        status: 'failed',
        failure: {
          turn_id: 'turn-2', error_code: 'AMBIGUOUS_TOOL_EFFECT',
          message: '无法确认上一次工具操作是否已经产生副作用。',
          resolution: '请刷新会话并核对审计记录；在人工确认前不要直接重试。',
          retryable: false,
        },
      },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    renderView()

    expect(await screen.findByText('无法确认上一次工具操作是否已经产生副作用。')).toBeInTheDocument()
    expect(screen.getByText(/人工确认前不要直接重试/)).toBeInTheDocument()
    expect(screen.queryByText('可以重试')).not.toBeInTheDocument()
  })

  it('restores the latest question for an explicit retryable model failure', async () => {
    const user = userEvent.setup()
    vi.mocked(useConversation).mockReturnValue({
      data: {
        ...conversation,
        status: 'failed',
        failure: {
          turn_id: 'turn-2', error_code: 'MODEL_CALL_FAILED',
          message: '模型暂时未能完成本轮处理。',
          resolution: '请稍后重新提交本轮请求。',
          retryable: true,
        },
      },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    renderView()

    await user.click(await screen.findByRole('button', { name: '编辑后再次发送' }))

    expect(screen.getByRole('textbox', { name: '发送给 Agent' })).toHaveValue(
      '比较两个 Agent 框架',
    )
  })
})
