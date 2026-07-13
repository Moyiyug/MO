import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useDecideConversationApproval } from '@/api/conversations'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import type { AgentApproval } from '@/types/agent'

import { ApprovalCard } from './ApprovalCard'

vi.mock('@/api/conversations', () => ({
  useDecideConversationApproval: vi.fn(),
}))

vi.mock('@/lib/idempotencyKey', () => ({
  createIdempotencyKey: vi.fn(),
}))

const mutateAsync = vi.fn()

const waitingApproval: AgentApproval = {
  id: 'approval-1',
  conversation_id: 'conversation-1',
  turn_id: 'turn-1',
  tool_call_id: 'call-1',
  status: 'waiting_user',
  reason: '需要访问受控能力',
  impact: '可能推进固定研究任务',
  required_action: '请选择批准或拒绝',
  risk: 'high',
  created_at: '2026-07-13T00:00:00Z',
  resolved_at: null,
}

describe('ApprovalCard', () => {
  beforeEach(() => {
    mutateAsync.mockReset()
    vi.mocked(createIdempotencyKey).mockReset()
    vi.mocked(createIdempotencyKey)
      .mockReturnValueOnce('approval:approve:key-1')
      .mockReturnValueOnce('approval:reject:key-2')
    vi.mocked(useDecideConversationApproval).mockReturnValue({
      mutateAsync,
      isPending: false,
    } as never)
  })

  it('renders reason, impact, required action, and risk without internal payloads', () => {
    render(<ApprovalCard approval={waitingApproval} />)

    expect(screen.getByText(waitingApproval.reason)).toBeInTheDocument()
    expect(screen.getByText(waitingApproval.impact)).toBeInTheDocument()
    expect(screen.getByText(waitingApproval.required_action)).toBeInTheDocument()
    expect(screen.getByText('高风险')).toBeInTheDocument()
    expect(screen.queryByText('call-1')).not.toBeInTheDocument()
  })

  it('replaces suspicious approval copy instead of exposing backend paths or credentials', () => {
    render(
      <ApprovalCard
        approval={{
          ...waitingApproval,
          reason: 'Read C:\\Users\\Admin\\secret.txt',
          impact: 'Use API_TOKEN=private',
          required_action: 'Open base_url https://private.example',
        }}
      />,
    )

    expect(screen.getByText('该操作需要显式确认。')).toBeInTheDocument()
    expect(screen.getByText('批准后可能推进受控研究操作。')).toBeInTheDocument()
    expect(screen.getByText('请选择批准或拒绝。')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('Users')
    expect(document.body).not.toHaveTextContent('API_TOKEN')
    expect(document.body).not.toHaveTextContent('private.example')
  })

  it.each([
    ['批准', 'approve', 'approval:approve:key-1'],
    ['拒绝', 'reject', 'approval:approve:key-1'],
  ] as const)(
    'submits %s once with a decision idempotency key and disables both actions while pending',
    async (buttonName, decision, expectedKey) => {
      const user = userEvent.setup()
      let resolveDecision: ((value: unknown) => void) | undefined
      mutateAsync.mockReturnValue(
        new Promise((resolve) => {
          resolveDecision = resolve
        }),
      )
      render(<ApprovalCard approval={waitingApproval} />)

      await user.dblClick(screen.getByRole('button', { name: buttonName }))

      expect(mutateAsync).toHaveBeenCalledTimes(1)
      expect(mutateAsync).toHaveBeenCalledWith({
        conversationId: 'conversation-1',
        approvalId: 'approval-1',
        payload: { decision, idempotency_key: expectedKey },
      })
      expect(screen.getByRole('button', { name: '批准' })).toBeDisabled()
      expect(screen.getByRole('button', { name: '拒绝' })).toBeDisabled()
      expect(screen.queryByText('已批准')).not.toBeInTheDocument()
      expect(screen.queryByText('已拒绝')).not.toBeInTheDocument()

      resolveDecision?.({ status: decision === 'approve' ? 'approved' : 'rejected' })
      await waitFor(() =>
        expect(screen.getByRole('button', { name: buttonName })).not.toBeDisabled(),
      )
      expect(screen.queryByText('已批准')).not.toBeInTheDocument()
      expect(screen.queryByText('已拒绝')).not.toBeInTheDocument()
    },
  )

  it('reuses the same key when retrying an ambiguous failure for the same decision', async () => {
    const user = userEvent.setup()
    mutateAsync
      .mockRejectedValueOnce(new Error('response lost'))
      .mockResolvedValueOnce({ status: 'approved' })
    render(<ApprovalCard approval={waitingApproval} />)

    await user.click(screen.getByRole('button', { name: '批准' }))
    await screen.findByRole('alert')
    await user.click(screen.getByRole('button', { name: '批准' }))

    await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(2))
    expect(createIdempotencyKey).toHaveBeenCalledTimes(1)
    expect(mutateAsync.mock.calls[0][0].payload.idempotency_key).toBe(
      mutateAsync.mock.calls[1][0].payload.idempotency_key,
    )
  })

  it('uses a new key when the decision changes and trusts resolved server props', async () => {
    const user = userEvent.setup()
    mutateAsync.mockRejectedValue(new Error('ambiguous'))
    const { rerender } = render(<ApprovalCard approval={waitingApproval} />)

    await user.click(screen.getByRole('button', { name: '批准' }))
    await screen.findByRole('alert')
    await user.click(screen.getByRole('button', { name: '拒绝' }))

    await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(2))
    expect(createIdempotencyKey).toHaveBeenCalledTimes(2)
    expect(mutateAsync.mock.calls[0][0].payload.idempotency_key).not.toBe(
      mutateAsync.mock.calls[1][0].payload.idempotency_key,
    )

    rerender(
      <ApprovalCard
        approval={{ ...waitingApproval, status: 'approved', resolved_at: 'now' }}
      />,
    )
    expect(screen.getByText('已批准')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '批准' })).not.toBeInTheDocument()
  })
})
