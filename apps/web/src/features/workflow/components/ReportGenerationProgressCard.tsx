import { useRef, useState } from 'react'

import { MOError } from '@/api/client'
import { decideReportRecovery, sourceStatusLines, submitDecision } from '@/api/reportV3'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import type { RecoveryAction } from '@/features/report/components/ReportRecoveryPanel'
import { ReportRecoveryPanel } from '@/features/report/components/ReportRecoveryPanel'
import { recoveryContextFromProgress } from '@/features/report/readerContract'
import type { ReportGenerationProgress } from '@/types'


interface ReportGenerationProgressCardProps {
  progress: ReportGenerationProgress
  onRefresh?: () => Promise<boolean | void>
  stale?: boolean
}

function formatDuration(totalSeconds: number): string {
  const minutes = Math.max(1, Math.ceil(totalSeconds / 60))
  if (minutes < 60) return `${minutes} 分钟`
  const hours = Math.floor(minutes / 60)
  const remainder = minutes % 60
  return remainder > 0 ? `${hours} 小时 ${remainder} 分钟` : `${hours} 小时`
}

function remainingCopy(progress: ReportGenerationProgress): string | null {
  const low = progress.estimated_remaining_seconds_low
  const high = progress.estimated_remaining_seconds_high
  if (low == null || high == null) return null
  return `预计剩余 ${formatDuration(low).replace(' 分钟', '')}–${formatDuration(high)}`
}

export function ReportGenerationProgressCard({
  progress,
  onRefresh,
  stale = false,
}: ReportGenerationProgressCardProps) {
  const recovery = recoveryContextFromProgress(progress)
  const [decision, setDecision] = useState<{
    interruptId: string
    state: 'pending' | 'accepted' | 'conflict' | 'unknown' | 'submit-error'
  } | null>(null)
  const sending = useRef<string | null>(null)
  const decisionState = recovery && decision?.interruptId === recovery.interrupt_id ? decision.state : null
  const locked = stale || Boolean(decisionState && decisionState !== 'submit-error')

  const decide = async (action: RecoveryAction, ack: boolean) => {
    if (!recovery || locked || sending.current === recovery.interrupt_id) return
    const interruptId = recovery.interrupt_id
    sending.current = interruptId
    setDecision({ interruptId, state: 'pending' })
    try {
      const descriptor = recovery.available_actions?.find((item) => item.action === action)
      if (descriptor) {
        await submitDecision(progress.task_id, descriptor, {
          budget: descriptor.suggested_budget,
          chargeAck: ack,
        })
      } else {
        await decideReportRecovery(progress.task_id, recovery, action, ack)
      }
      setDecision({ interruptId, state: 'accepted' })
      void onRefresh?.()
    } catch (error) {
      const state = error instanceof MOError && error.status > 0 && error.status < 500
        ? (error.status === 409 ? 'conflict' : 'submit-error')
        : 'unknown'
      setDecision({ interruptId, state })
    } finally {
      if (sending.current === interruptId) sending.current = null
    }
  }
  const shownPercent = progress.blocker_reason
    ? Math.min(99, progress.progress_percent)
    : progress.progress_percent
  const remaining = remainingCopy(progress)
  const sourceLines = sourceStatusLines(progress)
  const awaitingApproval = recovery != null
  const isSlow =
    !awaitingApproval &&
    (progress.wait_state === 'waiting_model' || progress.wait_state === 'long_running')

  return (
    <section
      aria-label="报告生成进度"
      className="mo-report-progress"
      data-state={awaitingApproval ? 'paused' : 'running'}
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="mo-report-progress-title">
            {awaitingApproval ? null : <span className="mo-ring" aria-hidden="true" />}
            {awaitingApproval ? '报告生成已暂停' : '正在生成最终科研报告'}
          </h2>
          {!awaitingApproval && <p className="m3-control-text text-m3-muted">{progress.message}</p>}
        </div>
        <p className="mo-report-progress-phase">
          <span>当前阶段</span>
          <strong>{progress.phase_label}</strong>
        </p>
      </div>

      <div className="mt-4">
        <div
          role="progressbar"
          aria-label="最终报告生成进度"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={shownPercent}
          className="mo-report-progress-track"
        >
          <div
            className="mo-report-progress-fill"
            style={{ width: `${shownPercent}%` }}
          />
        </div>
        <div className="mo-report-progress-meta">
          <span className="mo-report-progress-pct">{shownPercent}%</span>
          <span>已用时 {formatDuration(progress.elapsed_seconds)}</span>
          {remaining && <span>{remaining}</span>}
        </div>
        <p className="m3-control-text text-m3-muted">
          百分比来自已持久化阶段；若质量复审触发定向修订，完成时间可能延长。
        </p>
      </div>

      {recovery ? (
        <ReportRecoveryPanel
          key={recovery.interrupt_id}
          locked={locked}
          approvalOnly
          savedPhase={progress.phase_label}
          gapSummary={progress.message}
          allowedActions={recovery.allowed_actions}
          descriptors={recovery.available_actions}
          chargeAckMessage={
            recovery.available_actions?.find((item) => item.requires.includes('charge_ack'))
              ?.charge_ack_message
          }
          unknownCharge={
            recovery.available_actions && recovery.available_actions.length > 0
              ? recovery.available_actions.some((item) => item.requires.includes('charge_ack'))
              : (recovery.requires_unknown_charge_ack ??
                (recovery.failure_code === 'MODEL_OUTCOME_UNKNOWN' ||
                  recovery.failure_code === 'UNKNOWN_LEGACY'))
          }
          failureCode={recovery.failure_code}
          nextAction={progress.next_action}
          requiredInput={progress.required_input}
          affectedSections={progress.current_section_label ? [progress.current_section_label] : []}
          idempotencyKey={`recovery-${recovery.interrupt_id}`}
          onDecide={(action, _key, ack) => decide(action, ack)}
        />
      ) : null}
      {decisionState && <ActionFeedback
        state={decisionState === 'accepted' ? 'waiting' : decisionState}
        title={decisionState === 'accepted' ? '恢复决定已提交，等待服务端确认' : undefined}
        description={decisionState === 'unknown' ? '暂时无法确认恢复决定是否已接收。请核对服务端状态。' : undefined}
        action={onRefresh && ['unknown', 'accepted', 'conflict'].includes(decisionState) && (
          <Button variant="outline" onClick={async () => {
            const refreshed = await onRefresh()
            if (refreshed && decisionState === 'conflict') setDecision(null)
          }}>核对报告恢复状态</Button>
        )}
      />}

      {sourceLines.length > 0 && (
        <ul className="mt-3 space-y-1 text-sm text-m3-on-warn" aria-label="摄取与资料状态">
          {sourceLines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}

      {progress.phase_completed_items != null && progress.phase_total_items != null && (
        <p className="mt-3 m3-control-text font-medium">
          已完成 {progress.phase_completed_items} / {progress.phase_total_items} 个章节
        </p>
      )}

      {isSlow && (
        <p className="mt-3 rounded-[var(--m3-r-md)] bg-m3-warn-surface px-3 py-2 text-sm text-m3-on-warn">
          本阶段响应较慢，但任务仍在运行；系统可能正在等待模型响应或执行受控重试。
        </p>
      )}
      {progress.can_leave_page && !awaitingApproval && (
        <p className="mt-3 m3-control-text text-m3-muted">
          可以安全离开此页面，任务会在后台继续；返回后将按服务端记录恢复进度。
        </p>
      )}
    </section>
  )
}
