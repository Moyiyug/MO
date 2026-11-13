import { useState } from 'react'

import { ChevronDown } from 'lucide-react'

import { recoveryOffersRetry } from '@/api/reportV3'
import { Check } from '@/components/ui/check'
import { Menu } from '@/components/ui/menu'
import type { ActionDescriptor } from '@/types'

export type RecoveryAction = 'approve_retry' | 'choose_bounded_report' | 'request_replan' | 'reject'

interface ReportRecoveryPanelProps {
  onApprove?: (idempotencyKey: string) => void | Promise<void>
  onDecide?: (
    action: RecoveryAction,
    idempotencyKey: string,
    chargeAcknowledged: boolean,
    startExecution?: boolean,
  ) => void | Promise<void>
  allowedActions?: RecoveryAction[]
  savedPhase?: string
  gapSummary?: string
  unknownCharge?: boolean
  descriptors?: ActionDescriptor[]
  chargeAckMessage?: string | null
  affectedSections?: string[]
  idempotencyKey?: string
  failureCode?: string | null
  nextAction?: string | null
  requiredInput?: string | null
  locked?: boolean
  approvalOnly?: boolean
}

const ACTIONS: Array<{ action: RecoveryAction; label: string }> = [
  { action: 'approve_retry', label: '批准本次重试' },
  { action: 'choose_bounded_report', label: '改为有限报告' },
  { action: 'request_replan', label: '回到研究计划' },
  { action: 'reject', label: '拒绝本次生成' },
]

/** The model account refused (no balance / bad key): a plain retry would fail the same way. */
const ACCOUNT_RETRY_LABEL: Record<string, { title: string; retry: string }> = {
  MODEL_QUOTA_EXHAUSTED: { title: '模型账户余额不足，请充值后重试', retry: '已充值，重新生成' },
  MODEL_AUTH_FAILED: { title: '模型服务认证失败，请检查 API Key 后重试', retry: '已修正，重新生成' },
}

export function ReportRecoveryPanel({
  onApprove,
  onDecide,
  allowedActions,
  savedPhase = '报告生成',
  gapSummary = '需要查看已保存的阶段后再继续。',
  unknownCharge = false,
  descriptors,
  chargeAckMessage = null,
  affectedSections = [],
  idempotencyKey = 'recovery-once',
  failureCode = null,
  nextAction = null,
  requiredInput = null,
  locked = false,
  approvalOnly = false,
}: ReportRecoveryPanelProps) {
  const [chargeAck, setChargeAck] = useState(false)
  const [confirmStart, setConfirmStart] = useState(false)
  const actions = allowedActions
    ? ACTIONS.filter((item) => allowedActions.includes(item.action))
    : ACTIONS.filter((item) => item.action !== 'approve_retry' || recoveryOffersRetry(failureCode))
  const chargeFromDescriptor = descriptors?.some((item) => item.requires.includes('charge_ack')) ?? false
  const showChargeAck = descriptors && descriptors.length > 0 ? chargeFromDescriptor : unknownCharge
  const descriptorMessage =
    descriptors?.find((item) => item.requires.includes('charge_ack'))?.charge_ack_message
  const chargeCopy =
    chargeAckMessage ||
    descriptorMessage ||
    '上次调用是否已经产生费用无法确定。批准重试前需要确认可能的重复费用，并且不会自动开始执行。'
  const decide = (action: RecoveryAction, startExecution = false) => {
    if (locked || !actions.some((entry) => entry.action === action) || (needsAckFor(action) && !chargeAck)) return
    if (onDecide) {
      if (startExecution) {
        void onDecide(action, idempotencyKey, chargeAck, true)
        return
      }
      void onDecide(action, idempotencyKey, chargeAck)
      return
    }
    if (action === 'approve_retry' && !startExecution) void onApprove?.(idempotencyKey)
  }
  const approveVisible = actions.some((item) => item.action === 'approve_retry')
  const approveDescriptor = descriptors?.find((item) => item.action === 'approve_retry')
  const approveNeedsAck = approveDescriptor
    ? approveDescriptor.requires.includes('charge_ack')
    : unknownCharge && approveVisible
  const needsAckFor = (action: RecoveryAction) => {
    const descriptor = descriptors?.find((entry) => entry.action === action)
    return descriptor
      ? descriptor.requires.includes('charge_ack')
      : unknownCharge && (action === 'approve_retry' || action === 'choose_bounded_report')
  }
  // AUDIT F4: one primary, one secondary (拒绝), everything else behind 更多选项 ▾
  const reject = actions.find((item) => item.action === 'reject')
  const rest = actions.filter((item) => item.action !== 'reject')
  const promoted = approveVisible ? null : rest[0] ?? null
  const more = rest.filter((item) => item !== promoted && (!approvalOnly || item.action !== 'approve_retry'))
  const notes = [gapSummary, nextAction, requiredInput].filter((text): text is string => Boolean(text))
  const account = failureCode ? ACCOUNT_RETRY_LABEL[failureCode] : undefined
  return (
    <section aria-label="报告恢复" className="ui-callout ui-callout--warning mo-recovery mt-4">
      <h2 className="mo-recovery-title">{account ? account.title : '报告生成已暂停，需要你决定是否继续'}</h2>
      <p className="mo-recovery-meta">已保存阶段：{savedPhase}</p>
      {notes.map((text) => <p key={text} className="mo-recovery-note">{text}</p>)}
      {affectedSections.length > 0 && <p className="mo-recovery-note">影响章节：{affectedSections.join('、')}</p>}
      {showChargeAck && (
        <div className="mo-recovery-charge">
          <p>{chargeCopy}</p>
          <label>
            <Check checked={chargeAck} disabled={locked} onChange={(event) => setChargeAck(event.target.checked)} aria-label="我已知晓可能产生重复费用" />
            我已知晓可能产生重复费用
          </label>
        </div>
      )}
      {confirmStart ? (
        <div className="mo-recovery-confirm" role="group" aria-label="确认开始执行">
          <p>批准后会立即开始执行。请再确认一次。</p>
          <div className="mo-recovery-actions">
            <button type="button" className="ui-btn ui-btn--primary" disabled={locked || (approveNeedsAck && !chargeAck)} onClick={() => decide('approve_retry', true)}>确认开始执行</button>
            <button type="button" className="ui-btn ui-btn--ghost" onClick={() => setConfirmStart(false)}>取消</button>
          </div>
        </div>
      ) : actions.length ? (
        <div className="mo-recovery-actions">
          {approveVisible ? (
            <button type="button" className="ui-btn ui-btn--primary" disabled={locked || (approveNeedsAck && !chargeAck)} onClick={() => approvalOnly ? decide('approve_retry') : setConfirmStart(true)}>
              {approvalOnly ? '批准本次重试' : account ? account.retry : '批准并开始'}
            </button>
          ) : promoted ? (
            <button type="button" className="ui-btn ui-btn--primary" disabled={locked || (needsAckFor(promoted.action) && !chargeAck)} onClick={() => decide(promoted.action)}>
              {promoted.label}
            </button>
          ) : null}
          {reject ? (
            <button type="button" className="ui-btn ui-btn--secondary" disabled={locked} onClick={() => decide('reject')}>拒绝</button>
          ) : null}
          {more.length ? (
            <Menu
              label="更多恢复选项"
              align="start"
              items={more.map((item) => ({
                key: item.action,
                label: item.action === 'approve_retry' ? '批准本次重试（稍后手动开始）' : item.label,
                disabled: locked || (needsAckFor(item.action) && !chargeAck),
                title: needsAckFor(item.action) && !chargeAck ? '先勾选“我已知晓可能产生重复费用”' : undefined,
                onSelect: () => decide(item.action),
              }))}
              trigger={(props) => (
                <button type="button" className="ui-btn ui-btn--ghost" {...props} disabled={locked}>
                  更多选项<ChevronDown aria-hidden="true" />
                </button>
              )}
            />
          ) : null}
        </div>
      ) : null}
    </section>
  )
}
