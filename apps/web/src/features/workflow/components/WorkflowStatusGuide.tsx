import type { ReactNode } from 'react'
import { Activity, ArrowRight } from 'lucide-react'
import { Link } from 'react-router-dom'

import { CTA_COPY } from '@/lib/uiCopy'
import type { TaskStatus } from '@/types'

interface WorkflowStatusGuideProps {
  taskStatus: TaskStatus
  planPath: string
  reportPath: string
  currentStepTitle?: string
  failedStepTitle?: string
  failedReason?: string | null
  reportRecovery: boolean
  onStart: () => void
  startPending: boolean
  counts: { total: number; completed: number; running: number; waiting_user: number; failed: number }
  hideRunning: boolean
  notices?: string[]
  children?: ReactNode
}

export function WorkflowStatusGuide({
  taskStatus,
  planPath,
  reportPath,
  currentStepTitle,
  failedStepTitle,
  failedReason,
  reportRecovery,
  onStart,
  startPending,
  counts,
  hideRunning,
  notices = [],
  children,
}: WorkflowStatusGuideProps) {
  const planWaiting = ['WAITING_USER_CLARIFICATION', 'WAITING_USER_APPROVAL', 'REPLANNING'].includes(taskStatus)
  const reportReady = ['REPORT_DRAFT', 'REVIEW_REQUIRED', 'DONE'].includes(taskStatus)
  const title = reportRecovery ? '报告等待恢复决定'
    : taskStatus === 'PLAN_APPROVED' ? '可以开始执行'
      : taskStatus === 'FAILED' ? (failedStepTitle ? `${failedStepTitle}执行失败` : '任务执行失败')
        : reportReady ? '报告可查看'
          : planWaiting ? '请先完成计划审阅'
            : currentStepTitle ?? '工作流进度'
  const action = reportRecovery ? null
    : taskStatus === 'PLAN_APPROVED' ? { label: CTA_COPY.execute }
      : reportReady ? { label: CTA_COPY.viewReport, href: reportPath }
        : planWaiting || taskStatus === 'FAILED' ? { label: '返回计划', href: planPath }
          : null

  return (
    <section className="m3-task-current" aria-labelledby="workflow-current-title">
      <div className="m3-task-current-heading">
        <Activity aria-hidden="true" />
        <h2 id="workflow-current-title">{title}</h2>
      </div>
      {reportRecovery ? <p>请在下方恢复面板里决定是否重试。</p> : null}
      {taskStatus === 'PLAN_APPROVED' && !reportRecovery ? <p>计划已经批准。开始后，工作流会按计划处理来源和研究步骤。</p> : null}
      {taskStatus === 'FAILED' && failedReason ? <p>{failedReason}</p> : null}
      <div className="m3-task-progress" aria-label="步骤状态">
        <p>
          已完成 {counts.completed} / {counts.total} 步
          {!hideRunning && counts.running > 0 && <span>执行中 {counts.running}</span>}
          {counts.waiting_user > 0 && <span>等待确认 {counts.waiting_user}</span>}
          {counts.failed > 0 && <span>失败 {counts.failed}</span>}
        </p>
        <div className="m3-task-progress-track" aria-hidden="true">
          <span style={{ inlineSize: `${counts.total ? counts.completed / counts.total * 100 : 0}%` }} />
        </div>
      </div>
      {notices.length > 0 && <div className="m3-control-text" role="status">{notices.map((line) => <p key={line}>{line}</p>)}</div>}
      {children}
      {action && (
        <div className="m3-task-current-actions">
          {action.href ? (
            <Link className="m3-btn m3-btn--filled" to={action.href}>{action.label}<ArrowRight aria-hidden="true" /></Link>
          ) : (
            <button type="button" className="m3-btn m3-btn--filled" disabled={startPending} onClick={onStart}>{action.label}</button>
          )}
        </div>
      )}
    </section>
  )
}
