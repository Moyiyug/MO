import { TaskStatusBadge } from '@/components/common/StatusBadge'
import { StatusGuide } from '@/components/common/StatusGuide'
import { CTA_COPY, PAGE_GUIDE_COPY } from '@/lib/uiCopy'
import type { TaskStatus } from '@/types'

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

  const primaryAction = reportRecovery
    ? undefined
    : planWaiting
    ? { label: '返回计划审阅', href: planPath }
    : waitingStepTitle
      ? { label: PAGE_GUIDE_COPY.workflow.primaryAction, onClick: onOpenWaiting }
      : taskStatus === 'PLAN_APPROVED'
        ? { label: '开始执行', onClick: onStart, disabled: startPending }
        : reportReady
          ? { label: CTA_COPY.viewReport, href: reportPath }
          : taskStatus === 'FAILED'
            ? { label: '返回计划', href: planPath }
            : undefined

  return (
    <StatusGuide
      title={PAGE_GUIDE_COPY.workflow.title}
      whatNow={PAGE_GUIDE_COPY.workflow.whatNow}
      blockReason={blockReason}
      severity={taskStatus === 'FAILED' ? 'blocked' : blockReason ? 'warning' : undefined}
      primaryAction={primaryAction}
      statusBadge={<TaskStatusBadge status={taskStatus} />}
      ornament="research-flow"
      ornamentLabel={false}
    />
  )
}
