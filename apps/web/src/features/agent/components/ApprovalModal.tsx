import * as DialogPrimitive from '@radix-ui/react-dialog'
import { ShieldAlert } from 'lucide-react'

import type { ApprovalStatus } from '@/types/agent'

import type { ApprovalCardModel } from '../presentationModels'
import { ApprovalCard } from './ApprovalCard'

export interface ApprovalModalProps {
  /** Pending approvals, oldest first. The modal shows the first and stays open until all are decided. */
  queue: ApprovalCardModel[]
  onResolved: (approvalId: string, status: Exclude<ApprovalStatus, 'waiting_user'>) => void
}

/**
 * Codex-style blocking approval: a data-changing Agent action waits here until the user
 * approves or rejects it. Escape and outside clicks do not dismiss it; the page behind is inert.
 */
export function ApprovalModal({ queue, onResolved }: ApprovalModalProps) {
  const current = queue[0]
  if (!current) return null
  const block = (event: Event) => event.preventDefault()
  return (
    <DialogPrimitive.Root open modal>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="ui-overlay mo-approval-overlay fixed inset-0 z-50" />
        <DialogPrimitive.Content
          className="ui-dialog mo-approval-modal fixed left-1/2 top-1/2 z-50 grid w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 -translate-y-1/2 gap-3 p-5"
          onEscapeKeyDown={block}
          onPointerDownOutside={block}
          onInteractOutside={block}
          aria-describedby="mo-approval-modal-desc"
        >
          <div className="flex items-center gap-2">
            <span className="mo-approval-modal-icon" aria-hidden><ShieldAlert className="size-5" /></span>
            <DialogPrimitive.Title className="flex-1 text-base font-semibold text-[var(--mo-ink)]">
              Agent 想要修改内容，需要你确认
            </DialogPrimitive.Title>
            {queue.length > 1 ? (
              <span className="mo-approval-modal-count" aria-label={`共 ${queue.length} 项待审批，这是第 1 项`}>
                1 / {queue.length}
              </span>
            ) : null}
          </div>
          <DialogPrimitive.Description id="mo-approval-modal-desc" className="text-sm text-[var(--mo-ink-muted)]">
            批准后才会执行；拒绝则不做任何改动。用 Tab 切换按钮，Enter 或空格确认。
          </DialogPrimitive.Description>
          <ApprovalCard key={current.approvalId} approval={current} onResolved={onResolved} />
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}
