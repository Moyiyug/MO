import { useState } from 'react'

import { recoveryOffersRetry } from '@/api/reportV3'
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
}

const ACTIONS: Array<{ action: RecoveryAction; label: string }> = [
  { action: 'approve_retry', label: '批准本次重试' },
  { action: 'choose_bounded_report', label: '改为有限报告' },
  { action: 'request_replan', label: '回到研究计划' },
  { action: 'reject', label: '拒绝本次生成' },
]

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
  return (
    <section aria-label="报告恢复" className="mt-4 border border-amber-300 bg-amber-50 p-4">
      <h2 className="text-base font-semibold text-amber-950">报告生成已暂停，需要批准后才能继续</h2>
      <p className="mt-1 text-sm text-amber-900">已保存阶段：{savedPhase}</p>
      <p className="mt-1 text-sm text-amber-900">{gapSummary}</p>
      {nextAction && <p className="mt-2 text-sm text-amber-950">{nextAction}</p>}
      {requiredInput && <p className="mt-2 text-sm text-amber-950">{requiredInput}</p>}
      {showChargeAck && (
        <p className="mt-2 text-sm text-amber-950">{chargeCopy}</p>
      )}
      {showChargeAck && (
        <label className="mt-2 flex items-center gap-2 text-sm text-amber-950">
          <input
            type="checkbox"
            checked={chargeAck}
            onChange={(event) => setChargeAck(event.target.checked)}
            aria-label="我已知晓可能产生重复费用"
          />
          我已知晓可能产生重复费用
        </label>
      )}
      {affectedSections.length > 0 && (
        <p className="mt-2 text-sm text-amber-900">影响章节：{affectedSections.join('、')}</p>
      )}
      {approveVisible && !confirmStart && (
        <button
          type="button"
          className="mt-3 border border-amber-700 bg-white px-3 py-2 text-sm font-medium text-amber-950"
          disabled={approveNeedsAck && !chargeAck}
          onClick={() => setConfirmStart(true)}
        >
          批准并立即开始
        </button>
      )}
      {confirmStart && (
        <div className="mt-3">
          <p className="text-sm text-amber-950">批准后会立即开始执行。请再确认一次。</p>
          <div className="mt-2 flex flex-wrap gap-2">
            <button
              type="button"
              className="border border-amber-700 bg-white px-3 py-2 text-sm font-medium text-amber-950"
              onClick={() => decide('approve_retry', true)}
            >
              确认开始执行
            </button>
            <button
              type="button"
              className="border border-amber-700 bg-white px-3 py-2 text-sm font-medium text-amber-950"
              onClick={() => setConfirmStart(false)}
            >
              取消
            </button>
          </div>
        </div>
      )}
      <div className="mt-3 flex flex-wrap gap-2">
        {actions.map((item) => {
          const descriptor = descriptors?.find((entry) => entry.action === item.action)
          const needsAck = descriptor
            ? descriptor.requires.includes('charge_ack')
            : unknownCharge &&
              (item.action === 'approve_retry' || item.action === 'choose_bounded_report')
          return (
            <button
              key={item.action}
              type="button"
              className="border border-amber-700 bg-white px-3 py-2 text-sm font-medium text-amber-950"
              disabled={needsAck && !chargeAck}
              onClick={() => decide(item.action)}
            >
              {item.label}
            </button>
          )
        })}
      </div>
    </section>
  )
}
