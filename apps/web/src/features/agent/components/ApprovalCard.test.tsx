import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useDecideConversationApproval } from '@/api/conversations'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import type { ApprovalCardModel } from '../presentationModels'

import { ApprovalCard } from './ApprovalCard'

vi.mock('@/api/conversations', () => ({
  useDecideConversationApproval: vi.fn(),
}))

vi.mock('@/lib/idempotencyKey', () => ({
  createIdempotencyKey: vi.fn(),
}))

const mutateAsync = vi.fn()

const waitingApproval: ApprovalCardModel = {
  approvalId: 'approval-1',
  conversationId: 'conversation-1',
  status: 'waiting_user',
  reason: '需要访问受控能力',
  impact: '可能推进固定研究任务',
  requiredAction: '请选择批准或拒绝',
  risk: 'high',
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
    expect(screen.getByText(waitingApproval.requiredAction)).toBeInTheDocument()
    expect(screen.getByText('高风险')).toBeInTheDocument()
    expect(screen.queryByText('call-1')).not.toBeInTheDocument()
  })

  it('replaces suspicious approval copy instead of exposing backend paths or credentials', () => {
    render(
      <ApprovalCard
        approval={{
          ...waitingApproval,
          reason: 'Read /mnt/data/private.txt',
          impact: `Use ${['xoxb', '1234567890', 'abcdefghijklmnop'].join('-')}`,
          requiredAction: 'Open base_url=https://private.example',
        }}
      />,
    )

    expect(screen.getByText('这个操作会改动研究内容，需要你确认后才会执行。')).toBeInTheDocument()
    expect(screen.getByText('批准后会执行上面的操作；拒绝则什么都不会改变。')).toBeInTheDocument()
    expect(screen.getByText('请选择批准或拒绝。')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('/mnt/data/private.txt')
    expect(document.body).not.toHaveTextContent('xoxb-')
    expect(document.body).not.toHaveTextContent('private.example')
  })

  it('labels omitted server risk as unknown instead of inventing a level', () => {
    render(<ApprovalCard approval={{ ...waitingApproval, risk: null }} />)

    expect(screen.getByText('需审批')).toBeInTheDocument()
    expect(screen.queryByText('低风险')).not.toBeInTheDocument()
    expect(screen.queryByText('中风险')).not.toBeInTheDocument()
    expect(screen.queryByText('高风险')).not.toBeInTheDocument()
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
      const onResolved = vi.fn()
      render(<ApprovalCard approval={waitingApproval} onResolved={onResolved} />)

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

      const resolvedStatus = decision === 'approve' ? 'approved' : 'rejected'
      resolveDecision?.({ status: resolvedStatus })
      expect(await screen.findByText(resolvedStatus === 'approved' ? '已批准' : '已拒绝')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: '批准' })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: '拒绝' })).not.toBeInTheDocument()
      expect(onResolved).toHaveBeenCalledWith('approval-1', resolvedStatus)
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
        approval={{ ...waitingApproval, status: 'approved' }}
      />,
    )
    expect(screen.getByText('已批准')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '批准' })).not.toBeInTheDocument()
  })

  it('reuses the first key after approve fail, reject fail, then approve retry', async () => {
    const user = userEvent.setup()
    vi.mocked(createIdempotencyKey)
      .mockReset()
      .mockReturnValueOnce('approval:approve:first')
      .mockReturnValueOnce('approval:reject:second')
    mutateAsync
      .mockRejectedValueOnce(new Error('approve response lost'))
      .mockRejectedValueOnce(new Error('reject response lost'))
      .mockResolvedValueOnce({ status: 'approved' })
    const { rerender } = render(<ApprovalCard approval={waitingApproval} />)

    await user.click(screen.getByRole('button', { name: '批准' }))
    await screen.findByRole('alert')
    await user.click(screen.getByRole('button', { name: '拒绝' }))
    await screen.findByRole('alert')
    await user.click(screen.getByRole('button', { name: '批准' }))

    await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(3))
    expect(mutateAsync.mock.calls.map((call) => call[0].payload.idempotency_key)).toEqual([
      'approval:approve:first',
      'approval:reject:second',
      'approval:approve:first',
    ])

    rerender(
      <ApprovalCard
        approval={{
          ...waitingApproval,
          approvalId: 'approval-2',
          status: 'waiting_user',
        }}
      />,
    )
    vi.mocked(createIdempotencyKey).mockReturnValueOnce('approval:approve:new-life')
    await user.click(screen.getByRole('button', { name: '批准' }))
    expect(mutateAsync.mock.calls[3][0].payload.idempotency_key).toBe(
      'approval:approve:new-life',
    )
  })

  it('starts a new key lifecycle after a server status transition', async () => {
    const user = userEvent.setup()
    vi.mocked(createIdempotencyKey)
      .mockReset()
      .mockReturnValueOnce('approval:approve:old-life')
      .mockReturnValueOnce('approval:approve:new-life')
    mutateAsync.mockRejectedValueOnce(new Error('ambiguous')).mockResolvedValueOnce({
      status: 'approved',
    })
    const { rerender } = render(<ApprovalCard approval={waitingApproval} />)

    await user.click(screen.getByRole('button', { name: '批准' }))
    await screen.findByRole('alert')
    rerender(<ApprovalCard approval={{ ...waitingApproval, status: 'approved' }} />)
    rerender(<ApprovalCard approval={waitingApproval} />)
    await user.click(screen.getByRole('button', { name: '批准' }))

    expect(mutateAsync.mock.calls[1][0].payload.idempotency_key).toBe(
      'approval:approve:new-life',
    )
  })

  it('sends a rejection comment only through 拒绝并说明', async () => {
    const user = userEvent.setup()
    mutateAsync.mockResolvedValue({ status: 'rejected' })
    vi.mocked(createIdempotencyKey).mockReset().mockReturnValue('approval:reject:key-c')
    render(<ApprovalCard approval={waitingApproval} />)

    await user.click(screen.getByRole('button', { name: '拒绝并说明' }))
    await user.type(screen.getByPlaceholderText('例如：只改第二段'), '只改第二段')
    await user.click(screen.getByRole('button', { name: '拒绝并发送说明' }))

    await waitFor(() => expect(mutateAsync).toHaveBeenCalledTimes(1))
    expect(mutateAsync.mock.calls[0][0].payload).toEqual({
      decision: 'reject',
      idempotency_key: 'approval:reject:key-c',
      comment: '只改第二段',
    })
  })
})
