import { decideReportRecovery, sourceStatusLines, submitDecision } from '@/api/reportV3'
import { ReportRecoveryPanel } from '@/features/report/components/ReportRecoveryPanel'
import { recoveryContextFromProgress } from '@/features/report/readerContract'
import type { ReportGenerationProgress } from '@/types'


interface ReportGenerationProgressCardProps {
  progress: ReportGenerationProgress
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
}: ReportGenerationProgressCardProps) {
  const recovery = recoveryContextFromProgress(progress)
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
      className="border border-blue-200 bg-blue-50/50 p-4 sm:p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="font-mono text-xs uppercase tracking-[0.18em] text-blue-700">
            REPORT / LIVE PROGRESS
          </p>
          <h2 className="mt-1 text-lg font-semibold text-[var(--mo-ink)]">
            {awaitingApproval ? '报告生成已暂停' : '正在生成最终科研报告'}
          </h2>
          <p className="mt-1 text-sm text-[var(--mo-ink-muted)]">{progress.message}</p>
        </div>
        <div className="border border-blue-200 bg-white px-3 py-2 text-right">
          <p className="text-xs text-[var(--mo-ink-muted)]">当前阶段</p>
          <p className="mt-0.5 text-sm font-medium text-blue-800">{progress.phase_label}</p>
        </div>
      </div>

      <div className="mt-4">
        <div
          role="progressbar"
          aria-label="最终报告生成进度"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={shownPercent}
          className="h-2 overflow-hidden bg-blue-100"
        >
          <div
            className="h-full bg-blue-600 transition-[width] duration-500"
            style={{ width: `${shownPercent}%` }}
          />
        </div>
        <div className="mt-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-sm">
          <span className="font-medium text-blue-900">{shownPercent}%</span>
          <span>已用时 {formatDuration(progress.elapsed_seconds)}</span>
          {remaining && <span>{remaining}</span>}
        </div>
        <p className="mt-1 text-xs text-[var(--mo-ink-muted)]">
          百分比来自已持久化阶段；若质量复审触发定向修订，完成时间可能延长。
        </p>
      </div>

      {recovery ? (
        <ReportRecoveryPanel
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
          onDecide={(action, _key, ack, startExecution) => {
            const descriptor = recovery.available_actions?.find((item) => item.action === action)
            if (descriptor) {
              void submitDecision(progress.task_id, descriptor, {
                budget: descriptor.suggested_budget,
                chargeAck: ack,
                startExecution,
              })
              return
            }
            void decideReportRecovery(progress.task_id, recovery, action, ack)
          }}
        />
      ) : null}

      {sourceLines.length > 0 && (
        <ul className="mt-3 space-y-1 text-sm text-amber-950" aria-label="摄取与资料状态">
          {sourceLines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}

      {progress.phase_completed_items != null && progress.phase_total_items != null && (
        <p className="mt-3 text-sm font-medium text-[var(--mo-ink)]">
          已完成 {progress.phase_completed_items} / {progress.phase_total_items} 个章节
        </p>
      )}

      {isSlow && (
        <p className="mt-3 border-l-2 border-amber-400 pl-3 text-sm text-amber-900">
          本阶段响应较慢，但任务仍在运行；系统可能正在等待模型响应或执行受控重试。
        </p>
      )}
      {progress.can_leave_page && !awaitingApproval && (
        <p className="mt-3 text-sm text-[var(--mo-ink-muted)]">
          可以安全离开此页面，任务会在后台继续；返回后将按服务端记录恢复进度。
        </p>
      )}
    </section>
  )
}
