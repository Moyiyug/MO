import { Button } from '@/components/ui/button'

import type { ApprovalCopy } from '../approvalCopy'

interface InlineApprovalCardProps {
  copy: ApprovalCopy
  pending: boolean
  onApprove: () => void
  onReject: () => void
  onOpenDetail: () => void
}

export function InlineApprovalCard({ copy, pending, onApprove, onReject, onOpenDetail }: InlineApprovalCardProps) {
  return (
    <section role="group" aria-label={copy.title}>
      <h3>{copy.title}</h3>
      {copy.why ? <p>{copy.why}</p> : null}
      <div className="mt-3 flex flex-wrap gap-2">
        <Button type="button" disabled={pending} onClick={onApprove}>{copy.approveLabel}</Button>
        <Button type="button" variant="outline" disabled={pending} onClick={onReject}>{copy.rejectLabel}</Button>
        <Button type="button" variant="ghost" onClick={onOpenDetail}>查看详情</Button>
      </div>
    </section>
  )
}
