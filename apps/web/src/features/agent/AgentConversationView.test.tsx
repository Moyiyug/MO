import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  fetchConversationMessages,
  useConversation,
  useDecideConversationApproval,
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
}

function renderView() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <AgentConversationView conversationId={conversation.id} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('AgentConversationView', () => {
  beforeEach(() => {
    useAgentUiStore.setState({ drafts: {}, contextDrawer: null, sidebarOpen: false })
    vi.mocked(useConversation).mockReturnValue({
      data: conversation, isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(fetchConversationMessages).mockResolvedValue({ items: messages, next_cursor: null })
    vi.mocked(useConversationStream).mockReturnValue(emptyStream)
    vi.mocked(useDecideConversationApproval).mockReturnValue({
      mutateAsync: vi.fn(), isPending: false,
    } as never)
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
    expect(screen.getByRole('link', { name: '查看证据 evidence/1' })).toHaveAttribute(
      'href', '/tasks/task%2F1/evidence#evidence-evidence%2F1',
    )
    expect(document.body).not.toHaveTextContent('workflow graph')
  })

  it('renders a real waiting payload as an actionable approval without inventing risk', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'waiting_user', active_turn_id: 'turn-2' },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({
      ...emptyStream,
      approvalEvents: { 'approval-1': waitingEvent },
    })
    renderView()

    expect(await screen.findByText('需要访问受控能力')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '批准' })).toBeInTheDocument()
    expect(screen.getByText('风险等级未由服务端提供')).toBeInTheDocument()
    expect(screen.getByLabelText('发送给 Agent')).toBeDisabled()
  })

  it('shows reconnecting and archived states and keeps the composer guarded by server status', async () => {
    vi.mocked(useConversation).mockReturnValue({
      data: { ...conversation, status: 'archived', archived_at: '2026-07-13T00:03:00Z' },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)
    vi.mocked(useConversationStream).mockReturnValue({ ...emptyStream, connection: 'reconnecting' })
    renderView()

    expect(await screen.findByRole('status')).toHaveTextContent('正在重新连接')
    expect(screen.getByText('此会话已归档')).toBeInTheDocument()
    expect(screen.getByLabelText('发送给 Agent')).toBeDisabled()
  })

  it('keeps loading and failure states local and offers retry', async () => {
    const refetch = vi.fn()
    vi.mocked(useConversation).mockReturnValue({
      data: undefined, isLoading: false, isError: true, error: new Error('private stack'), refetch,
    } as never)
    renderView()

    expect(screen.getByRole('alert')).toHaveTextContent('会话暂时无法加载')
    expect(document.body).not.toHaveTextContent('private stack')
    await userEvent.click(screen.getByRole('button', { name: '重试加载会话' }))
    expect(refetch).toHaveBeenCalledOnce()
  })

  it('loads long history through TanStack pages instead of copying server state to Zustand', async () => {
    vi.mocked(fetchConversationMessages)
      .mockResolvedValueOnce({ items: messages, next_cursor: '200' })
      .mockResolvedValueOnce({ items: [{ ...messages[1], id: 'message-201', seq: 201, content: '后续记录' }], next_cursor: null })
    renderView()

    await screen.findByText('已建立研究任务。')
    await userEvent.click(screen.getByRole('button', { name: '加载更多消息' }))
    expect(await screen.findByText('后续记录')).toBeInTheDocument()
    expect(fetchConversationMessages).toHaveBeenLastCalledWith(conversation.id, {
      limit: 200,
      cursor: 200,
    })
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
    })
    renderView()

    expect(await screen.findByText('等待持久化确认')).toBeInTheDocument()
    await waitFor(() => expect(fetchConversationMessages).toHaveBeenCalled())
    await waitFor(() => expect(refetch).toHaveBeenCalledOnce())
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
})
