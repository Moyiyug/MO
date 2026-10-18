import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { DEFAULT_APPROVAL_COPY } from '../approvalCopy'
import { InlineApprovalCard } from './InlineApprovalCard'

const copy = { ...DEFAULT_APPROVAL_COPY, why: '需要你看一眼再继续' }

describe('InlineApprovalCard', () => {
  it('uses the copy for its labels and calls the matching action', async () => {
    const user = userEvent.setup()
    const onApprove = vi.fn()
    const onReject = vi.fn()
    const onOpenDetail = vi.fn()
    render(
      <InlineApprovalCard
        copy={copy}
        pending={false}
        onApprove={onApprove}
        onReject={onReject}
        onOpenDetail={onOpenDetail}
      />,
    )
    expect(screen.getByRole('group', { name: copy.title })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: copy.approveLabel }))
    await user.click(screen.getByRole('button', { name: copy.rejectLabel }))
    await user.click(screen.getByRole('button', { name: '查看详情' }))
    expect(onApprove).toHaveBeenCalledOnce()
    expect(onReject).toHaveBeenCalledOnce()
    expect(onOpenDetail).toHaveBeenCalledOnce()
  })

  it('disables approve and reject while the decision is pending', () => {
    render(
      <InlineApprovalCard
        copy={copy}
        pending
        onApprove={vi.fn()}
        onReject={vi.fn()}
        onOpenDetail={vi.fn()}
      />,
    )
    expect(screen.getByRole('button', { name: copy.approveLabel })).toBeDisabled()
    expect(screen.getByRole('button', { name: copy.rejectLabel })).toBeDisabled()
  })
})
