import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { DEFAULT_APPROVAL_COPY } from '../approvalCopy'
import { InlineApprovalCard } from './InlineApprovalCard'

const copy = { ...DEFAULT_APPROVAL_COPY, why: '需要你看一眼再继续' }

describe('InlineApprovalCard', () => {
  it('can use a concrete action heading with the explanation supplied alongside its objects', () => {
    const view = render(<InlineApprovalCard copy={copy} heading="下载仓库" showWhy={false} pending={false} onApprove={vi.fn()} onReject={vi.fn()} onOpenDetail={vi.fn()}><p>具体对象与后果</p></InlineApprovalCard>)
    expect(screen.getByRole('heading', { name: '下载仓库' })).toBeVisible()
    expect(screen.queryByText(copy.title)).not.toBeInTheDocument()
    expect(screen.queryByText(copy.why)).not.toBeInTheDocument()
    expect(screen.getByText('具体对象与后果')).toBeVisible()
    expect(screen.getByRole('button', { name: copy.approveLabel })).toBeEnabled()
    view.rerender(<InlineApprovalCard copy={copy} heading={null} showWhy={false} pending={false} onApprove={vi.fn()} onReject={vi.fn()} onOpenDetail={vi.fn()} />)
    expect(screen.queryByRole('heading')).not.toBeInTheDocument()
  })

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
