import { AlertTriangle, Check, ShieldAlert, X } from 'lucide-react'
import { useRef, useState } from 'react'

import { useDecideConversationApproval } from '@/api/conversations'
import { Button } from '@/components/ui/button'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import type { AgentApproval, ApprovalDecision } from '@/types/agent'

import { safeBusinessText } from '../toolPresentation'

const RISK_LABEL = { low: '低风险', medium: '中风险', high: '高风险' } as const

interface PendingDecision {
  approvalId: string
  decision: ApprovalDecision
  idempotencyKey: string
}

interface LocalDecisionState {
  approvalId: string
  submitting: boolean
  failed: boolean
}

export interface ApprovalCardProps {
  approval: AgentApproval
}

export function ApprovalCard({ approval }: ApprovalCardProps) {
  const decideApproval = useDecideConversationApproval()
  const inFlightRef = useRef<{ approvalId: string } | null>(null)
  const pendingDecisionRef = useRef<PendingDecision | null>(null)
  const [localState, setLocalState] = useState<LocalDecisionState>({
    approvalId: approval.id,
    submitting: false,
    failed: false,
  })
  const submitting =
    localState.approvalId === approval.id && localState.submitting
  const failed = localState.approvalId === approval.id && localState.failed

  const decide = async (decision: ApprovalDecision) => {
    if (
      approval.status !== 'waiting_user' ||
      inFlightRef.current?.approvalId === approval.id ||
      submitting
    ) {
      return
    }
    const request = { approvalId: approval.id }
    inFlightRef.current = request
    setLocalState({ approvalId: approval.id, submitting: true, failed: false })
    const previous = pendingDecisionRef.current
    const submission =
      previous?.approvalId === approval.id && previous.decision === decision
        ? previous
        : {
            approvalId: approval.id,
            decision,
            idempotencyKey: createIdempotencyKey(`approval:${decision}`),
          }
    pendingDecisionRef.current = submission

    try {
      await decideApproval.mutateAsync({
        conversationId: approval.conversation_id,
        approvalId: approval.id,
        payload: {
          decision,
          idempotency_key: submission.idempotencyKey,
        },
      })
    } catch {
      if (inFlightRef.current === request) {
        setLocalState({
          approvalId: approval.id,
          submitting: false,
          failed: true,
        })
      }
    } finally {
      if (inFlightRef.current === request) {
        inFlightRef.current = null
        setLocalState((current) =>
          current.approvalId === approval.id
            ? { ...current, submitting: false }
            : current,
        )
      }
    }
  }

  if (approval.status !== 'waiting_user') {
    const approved = approval.status === 'approved'
    return (
      <section
        aria-label="审批结果"
        className={`min-w-0 border p-4 text-sm ${
          approved
            ? 'border-emerald-200 bg-emerald-50/60 text-emerald-950'
            : 'border-slate-200 bg-slate-50 text-slate-800'
        }`}
      >
        <p className="flex items-center gap-2 font-semibold">
          {approved ? <Check aria-hidden="true" /> : <X aria-hidden="true" />}
          {approved ? '已批准' : '已拒绝'}
        </p>
      </section>
    )
  }

  const disabled = submitting || decideApproval.isPending
  const reason = safeBusinessText(
    approval.reason,
    '该操作需要显式确认。',
  )
  const impact = safeBusinessText(
    approval.impact,
    '批准后可能推进受控研究操作。',
  )
  const requiredAction = safeBusinessText(
    approval.required_action,
    '请选择批准或拒绝。',
  )

  return (
    <section
      aria-label="等待审批"
      className="min-w-0 border border-amber-300 bg-amber-50/65 p-4 shadow-sm transition-colors motion-reduce:transition-none"
    >
      <div className="flex min-w-0 items-start gap-3">
        <ShieldAlert aria-hidden="true" className="mt-0.5 size-5 shrink-0 text-amber-800" />
        <div className="min-w-0 flex-1 space-y-3">
          <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold text-amber-950">需要你的确认</h3>
            <span className="rounded-full border border-amber-400/70 bg-white/65 px-2 py-0.5 text-xs font-medium text-amber-900">
              {RISK_LABEL[approval.risk]}
            </span>
          </div>
          <dl className="grid min-w-0 gap-2 text-sm">
            <div>
              <dt className="text-xs font-medium text-amber-800">原因</dt>
              <dd className="mt-0.5 break-words text-amber-950">{reason}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-amber-800">可能影响</dt>
              <dd className="mt-0.5 break-words text-amber-950">{impact}</dd>
            </div>
            <div>
              <dt className="text-xs font-medium text-amber-800">需要你做什么</dt>
              <dd className="mt-0.5 break-words text-amber-950">
                {requiredAction}
              </dd>
            </div>
          </dl>
          {failed ? (
            <p role="alert" className="flex items-center gap-1.5 text-sm text-red-700">
              <AlertTriangle aria-hidden="true" className="size-4" />
              未能确认服务器结果。请检查连接后重试；相同决定不会重复执行。
            </p>
          ) : null}
          <div className="flex min-w-0 flex-wrap justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={disabled}
              onClick={() => void decide('reject')}
            >
              <X aria-hidden="true" />
              拒绝
            </Button>
            <Button
              type="button"
              disabled={disabled}
              onClick={() => void decide('approve')}
            >
              <Check aria-hidden="true" />
              批准
            </Button>
          </div>
        </div>
      </div>
    </section>
  )
}
