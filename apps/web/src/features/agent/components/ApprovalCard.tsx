import { AlertTriangle, Check, MessageSquareText, ShieldAlert, X } from 'lucide-react'
import { useRef, useState } from 'react'

import { useDecideConversationApproval } from '@/api/conversations'
import { Button } from '@/components/ui/button'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import type { ApprovalDecision, ApprovalStatus } from '@/types/agent'

import type { ApprovalCardModel } from '../presentationModels'
import { safeBusinessText } from '../toolPresentation'

/** Report sentences arrive Markdown-escaped (`0\\.50`); show them as the reader sees them. */
function unescapeMarkdown(text: string): string {
  return text.replace(/\\([\\`*_{}[\]()#+\-.!|>~])/g, '$1')
}

const RISK_LABEL = { low: '低风险', medium: '中风险', high: '高风险' } as const

interface LocalDecisionState {
  approvalId: string
  submitting: boolean
  failed: boolean
}

export interface ApprovalCardProps {
  approval: ApprovalCardModel
  onResolved?: (approvalId: string, status: Exclude<ApprovalStatus, 'waiting_user'>) => void
}

export function ApprovalCard({ approval, onResolved }: ApprovalCardProps) {
  return (
    <ApprovalCardContent
      key={`${approval.approvalId}:${approval.status}`}
      approval={approval}
      onResolved={onResolved}
    />
  )
}

function ApprovalCardContent({ approval, onResolved }: ApprovalCardProps) {
  const decideApproval = useDecideConversationApproval()
  const inFlightRef = useRef<{ approvalId: string } | null>(null)
  const [decisionKeys, setDecisionKeys] = useState<
    Partial<Record<ApprovalDecision, string>>
  >({})
  const [resolvedStatus, setResolvedStatus] = useState<
    Exclude<ApprovalStatus, 'waiting_user'> | null
  >(approval.status === 'waiting_user' ? null : approval.status)
  const effectiveStatus = resolvedStatus ?? approval.status
  const [localState, setLocalState] = useState<LocalDecisionState>({
    approvalId: approval.approvalId,
    submitting: false,
    failed: false,
  })
  const submitting =
    localState.approvalId === approval.approvalId && localState.submitting
  const failed =
    localState.approvalId === approval.approvalId && localState.failed

  const [commenting, setCommenting] = useState(false)
  const [comment, setComment] = useState('')

  const decide = async (decision: ApprovalDecision, rejectComment?: string) => {
    if (
      effectiveStatus !== 'waiting_user' ||
      inFlightRef.current?.approvalId === approval.approvalId ||
      submitting
    ) {
      return
    }
    const request = { approvalId: approval.approvalId }
    inFlightRef.current = request
    setLocalState({
      approvalId: approval.approvalId,
      submitting: true,
      failed: false,
    })
    let idempotencyKey = decisionKeys[decision]
    if (!idempotencyKey) {
      idempotencyKey = createIdempotencyKey(`approval:${decision}`)
      setDecisionKeys((current) => ({
        ...current,
        [decision]: idempotencyKey,
      }))
    }

    try {
      const result = await decideApproval.mutateAsync({
        conversationId: approval.conversationId,
        approvalId: approval.approvalId,
        payload: {
          decision,
          idempotency_key: idempotencyKey,
          ...(decision === 'reject' && rejectComment?.trim()
            ? { comment: rejectComment.trim() }
            : {}),
        },
      })
      if (result.status === 'approved' || result.status === 'rejected') {
        setResolvedStatus(result.status)
        onResolved?.(approval.approvalId, result.status)
      }
    } catch {
      if (inFlightRef.current === request) {
        setLocalState({
          approvalId: approval.approvalId,
          submitting: false,
          failed: true,
        })
      }
    } finally {
      if (inFlightRef.current === request) {
        inFlightRef.current = null
        setLocalState((current) =>
          current.approvalId === approval.approvalId
            ? { ...current, submitting: false }
            : current,
        )
      }
    }
  }

  if (effectiveStatus !== 'waiting_user') {
    const approved = effectiveStatus === 'approved'
    return (
      <section
        aria-label="审批结果"
        className={`mo-approval-result min-w-0 ${approved ? 'is-approved' : 'is-rejected'}`}
      >
        <p className="flex items-center gap-2 font-medium">
          {approved ? <Check aria-hidden="true" className="size-4" /> : <X aria-hidden="true" className="size-4" />}
          {approved ? '已批准' : '已拒绝'}
          {approval.actionTitle ? <span className="font-normal text-[var(--mo-ink-muted)]">· {approval.actionTitle}</span> : null}
        </p>
      </section>
    )
  }

  const disabled = submitting || decideApproval.isPending
  const zh = (value: string | null | undefined, fallback: string) => {
    const text = safeBusinessText(value ?? '', '')
    return text && /[\u3400-\u9fff]/.test(text) ? text : fallback
  }
  const reason = zh(approval.reason, '这个操作会改动研究内容，需要你确认后才会执行。')
  const impact = zh(approval.impact, '批准后会执行上面的操作；拒绝则什么都不会改变。')
  const requiredAction = zh(approval.requiredAction, '请选择批准或拒绝。')

  const details = approval.details ?? []
  const original = details.find((item) => item.kind === 'quote' || item.label === '原句')
  const rewritten = details.find((item) => item.kind === 'rewrite' || item.label === '改写为')
  const plainDetails = details.filter((item) => item !== original && item !== rewritten)
  const actionTitle = safeBusinessText(approval.actionTitle ?? '', '') || '需要你的确认'

  return (
    <section
      aria-label="等待审批"
      className="mo-approval-card min-w-0 transition-colors motion-reduce:transition-none"
    >
      <header className="flex min-w-0 items-center gap-2">
        <ShieldAlert aria-hidden="true" className="size-4 shrink-0 text-[var(--ui-warning)]" />
        <h3 className="min-w-0 flex-1 truncate text-[15px] font-semibold text-[var(--mo-ink)]">{actionTitle}</h3>
        <span className="mo-approval-risk">
          {approval.risk ? RISK_LABEL[approval.risk] : '需审批'}
        </span>
      </header>
      {plainDetails.length > 0 ? (
        <dl className="mo-approval-details">
          {plainDetails.map((item) => (
            <div key={`${item.label}:${item.value.slice(0, 24)}`}>
              <dt>{item.label}</dt>
              <dd>{safeBusinessText(item.value, '—')}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {original || rewritten ? (
        <div className="mo-approval-diff" aria-label="改写对比">
          {original ? (
            <p className="mo-approval-diff-old">
              <span>原句</span>
              <del>{unescapeMarkdown(safeBusinessText(original.value, '—'))}</del>
            </p>
          ) : null}
          {rewritten ? (
            <p className="mo-approval-diff-new">
              <span>改写为</span>
              <ins>{unescapeMarkdown(safeBusinessText(rewritten.value, '—'))}</ins>
            </p>
          ) : null}
        </div>
      ) : null}
      <details className="mo-approval-why" open={details.length === 0}>
        <summary>为什么需要审批</summary>
        <dl className="grid min-w-0 gap-2 text-sm">
          <div>
            <dt className="text-xs font-medium text-[var(--mo-ink-muted)]">原因</dt>
            <dd className="mt-0.5 break-words">{reason}</dd>
          </div>
          <div>
            <dt className="text-xs font-medium text-[var(--mo-ink-muted)]">可能影响</dt>
            <dd className="mt-0.5 break-words">{impact}</dd>
          </div>
          <div>
            <dt className="text-xs font-medium text-[var(--mo-ink-muted)]">需要你做什么</dt>
            <dd className="mt-0.5 break-words">{requiredAction}</dd>
          </div>
        </dl>
      </details>
      {failed ? (
        <p role="alert" className="flex items-center gap-1.5 text-sm text-m3-error">
          <AlertTriangle aria-hidden="true" className="size-4" />
          未能确认服务器结果。请检查连接后重试；相同决定不会重复执行。
        </p>
      ) : null}
      {commenting ? (
        <div className="mo-approval-comment grid gap-2">
          <label className="text-xs font-medium text-[var(--mo-ink-muted)]" htmlFor={`reject-${approval.approvalId}`}>
            说说哪里不对、想怎么改（Agent 会按你的说明换一种做法）
          </label>
          <textarea
            id={`reject-${approval.approvalId}`}
            className="min-h-16 w-full resize-y rounded-md border border-[var(--mo-line)] bg-transparent px-2.5 py-1.5 text-sm"
            maxLength={500}
            placeholder="例如：只改第二段"
            value={comment}
            onChange={(event) => setComment(event.target.value)}
          />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" size="sm" disabled={disabled} onClick={() => setCommenting(false)}>
              取消
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={disabled || !comment.trim()}
              onClick={() => void decide('reject', comment)}
            >
              <X aria-hidden="true" />
              拒绝并发送说明
            </Button>
          </div>
        </div>
      ) : null}
      <div className="flex min-w-0 flex-wrap justify-end gap-2">
        {commenting ? null : (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            disabled={disabled}
            onClick={() => setCommenting(true)}
          >
            <MessageSquareText aria-hidden="true" />
            拒绝并说明
          </Button>
        )}
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={disabled}
          onClick={() => void decide('reject')}
        >
          <X aria-hidden="true" />
          拒绝
        </Button>
        <Button
          type="button"
          size="sm"
          disabled={disabled}
          onClick={() => void decide('approve')}
        >
          <Check aria-hidden="true" />
          批准
        </Button>
      </div>
    </section>
  )
}
