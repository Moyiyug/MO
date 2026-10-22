import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useDecideConversationApproval } from '@/api/conversations'
import type { ApprovalCardModel } from '../presentationModels'

import { ApprovalModal } from './ApprovalModal'

vi.mock('@/api/conversations', () => ({ useDecideConversationApproval: vi.fn() }))

const mutateAsync = vi.fn()
const make = (id: string, title: string): ApprovalCardModel => ({
  approvalId: id,
  conversationId: 'c1',
  status: 'waiting_user',
  reason: '需要访问受控能力',
  impact: '会改动报告',
  requiredAction: '请选择批准或拒绝',
  risk: 'medium',
  actionTitle: title,
})

describe('ApprovalModal', () => {
  beforeEach(() => {
    mutateAsync.mockReset()
    vi.mocked(useDecideConversationApproval).mockReturnValue({ mutateAsync, isPending: false } as never)
  })

  it('renders nothing without pending approvals', () => {
    render(<ApprovalModal queue={[]} onResolved={() => {}} />)
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('blocks with a dialog, shows the queue position and ignores Escape', async () => {
    const user = userEvent.setup()
    render(<ApprovalModal queue={[make('a1', '改写第二段'), make('a2', '删除来源')]} onResolved={() => {}} />)
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveTextContent('改写第二段')
    expect(screen.getByLabelText('共 2 项待审批，这是第 1 项')).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })

  it('is keyboard operable and reports the decision', async () => {
    const user = userEvent.setup()
    const onResolved = vi.fn()
    mutateAsync.mockResolvedValue({ status: 'approved' })
    render(<ApprovalModal queue={[make('a1', '改写第二段')]} onResolved={onResolved} />)
    const approve = screen.getByRole('button', { name: '批准' })
    approve.focus()
    await user.keyboard('{Enter}')
    await waitFor(() => expect(onResolved).toHaveBeenCalledWith('a1', 'approved'))
  })
})
