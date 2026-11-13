import { Button } from '@/components/ui/button'
import type { ReactNode } from 'react'

import type { ApprovalCopy } from '../approvalCopy'

interface InlineApprovalCardProps {
  copy: ApprovalCopy
  heading?: string | null
  showWhy?: boolean
  pending: boolean
  approvalUnavailable?: boolean
  children?: ReactNode
  onApprove: () => void
  onReject: () => void
  onOpenDetail: () => void
}

export function InlineApprovalCard({ copy, heading, showWhy = true, pending, approvalUnavailable, children, onApprove, onReject, onOpenDetail }: InlineApprovalCardProps) {
  return (
    <section role="group" aria-label={copy.title}>
      {heading !== null && <h3>{heading ?? copy.title}</h3>}
      {showWhy && copy.why ? <p>{copy.why}</p> : null}
      {children}
      <div className="m3-task-current-actions">
        {!approvalUnavailable && <Button type="button" disabled={pending} onClick={onApprove}>{copy.approveLabel}</Button>}
        <Button type="button" variant="outline" disabled={pending} onClick={onReject}>{copy.rejectLabel}</Button>
        <Button type="button" variant="ghost" onClick={onOpenDetail}>查看详情</Button>
      </div>
    </section>
  )
}
