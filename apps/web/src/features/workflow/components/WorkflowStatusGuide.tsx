import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { CTA_COPY, PAGE_GUIDE_COPY } from '@/lib/uiCopy'
import type { TaskStatus } from '@/types'

export interface WorkflowCounts {
  total: number
  completed: number
  running: number
  waiting_user: number
  failed: number
}

interface WorkflowStatusGuideProps {
  taskStatus: TaskStatus
  planPath: string
  reportPath: string
  waitingStepTitle?: string
  failedStepTitle?: string
  /** Plain-language failure cause (e.g. ingest code mapped by ingestFailureText). */
  failedReason?: string | null
  /** Report recovery is a decision on this page, not a return to plan review. */
  reportRecovery?: boolean
  onOpenWaiting: () => void
  onStart: () => void
  startPending: boolean
  counts: WorkflowCounts
  /** Hide the running count while report recovery is the decision on this page. */
  hideRunning?: boolean
  /** Other one-line notices (report paused, progress unavailable) merged into the single callout. */
  notices?: string[]
  /** Secondary tools rendered on the right of the summary line. */
  tools?: ReactNode
}

export function WorkflowStatusGuide({
  taskStatus,
  planPath,
  reportPath,
  waitingStepTitle,
  failedStepTitle,
  failedReason,
  reportRecovery = false,
  onOpenWaiting,
  onStart,
  startPending,
  counts,
  hideRunning = false,
  notices = [],
  tools,
}: WorkflowStatusGuideProps) {
  const planWaiting =
    !reportRecovery &&
    (taskStatus === 'WAITING_USER_CLARIFICATION' ||
    taskStatus === 'WAITING_USER_APPROVAL' ||
    taskStatus === 'REPLANNING')
  const reportReady =
    taskStatus === 'REPORT_DRAFT' ||
    taskStatus === 'REVIEW_REQUIRED' ||
    taskStatus === 'DONE'
  const blockReason = reportRecovery
    ? '报告生成已暂停。请在下方恢复面板里决定是否重试；步骤批准不能继续这一步。'
    : planWaiting
    ? '计划阶段尚未完成，请返回计划审阅页。'
    : waitingStepTitle
      ? `节点「${waitingStepTitle}」需要你的审批才能继续。`
      : taskStatus === 'FAILED'
        ? failedReason
          ? `${failedStepTitle ? `节点「${failedStepTitle}」执行失败：` : ''}${failedReason}`
          : failedStepTitle
          ? `节点「${failedStepTitle}」执行失败，请查看详情或重规划。`
          : '任务执行失败，请查看节点详情或返回计划页重规划。'
        : undefined

  const primaryAction: { label: string; href?: string; onClick?: () => void; disabled?: boolean } | undefined = reportRecovery
    ? undefined
    : planWaiting
    ? { label: '返回计划审阅', href: planPath }
    : waitingStepTitle
      ? { label: PAGE_GUIDE_COPY.workflow.primaryAction, onClick: onOpenWaiting }
      : taskStatus === 'PLAN_APPROVED'
        ? { label: CTA_COPY.execute, onClick: onStart, disabled: startPending }
        : reportReady
          ? { label: CTA_COPY.viewReport, href: reportPath }
          : taskStatus === 'FAILED'
            ? { label: '返回计划', href: planPath }
            : undefined

  const lines = [blockReason, ...notices].filter((line): line is string => Boolean(line))
  const tone = taskStatus === 'FAILED' ? 'danger' : 'warning'
  const extras: { key: string; label: string; value: number; tone: string }[] = [
    ...(hideRunning ? [] : [{ key: 'running', label: '执行中', value: counts.running, tone: 'is-running' }]),
    { key: 'waiting', label: '等待确认', value: counts.waiting_user, tone: 'is-waiting' },
    { key: 'failed', label: '失败', value: counts.failed, tone: 'is-failed' },
  ].filter((item) => item.value > 0)

  return (
    <section className="mo-flow-summary" aria-label={PAGE_GUIDE_COPY.workflow.title}>
      <div className="mo-flow-summary-line">
        <h2 className="sr-only">{PAGE_GUIDE_COPY.workflow.title}</h2>
        <p className="mo-flow-summary-count">
          <span>{counts.total} 步</span>
          <span aria-hidden="true">·</span>
          <span>已完成 {counts.completed}</span>
          {extras.map((item) => (
            <span key={item.key} className={`mo-flow-summary-flag ${item.tone}`}>
              <span className="ui-dot" aria-hidden="true" />
              {item.label} {item.value}
            </span>
          ))}
        </p>
        <div className="mo-flow-summary-tools">
          {tools}
          {primaryAction ? (
            primaryAction.href ? (
              <Link className="ui-btn ui-btn--primary ui-btn--sm" to={primaryAction.href}>{primaryAction.label}</Link>
            ) : (
              <button
                type="button"
                className="ui-btn ui-btn--primary ui-btn--sm"
                disabled={primaryAction.disabled}
                onClick={primaryAction.onClick}
              >
                {primaryAction.label}
              </button>
            )
          ) : null}
        </div>
      </div>
      {lines.length > 0 ? (
        <div role="status" className={`ui-callout ui-callout--${tone} mo-flow-summary-note`}>
          {lines.map((line) => <p key={line}>{line}</p>)}
        </div>
      ) : null}
    </section>
  )
}
