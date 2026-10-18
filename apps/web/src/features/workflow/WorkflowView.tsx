import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { subscribeEvents, useApproveStep, useStartExecution } from '@/api/events'
import { useReportProgress } from '@/api/reportV3'
import { usePlan, useTask } from '@/api/tasks'
import { ingestFailureText } from '@/lib/ingestFailure'
import { PageSkeleton } from '@/components/common/PageSkeleton'
import { QueryState } from '@/components/common/QueryState'
import { SupportingDrawer } from '@/components/common/SupportingDrawer'
import { MetricChip } from '@/components/common/visual'
import { Button } from '@/components/ui/button'
import { requestReportNotifyPermission, useReportReadyNotice } from '@/features/tasks/useReportReadyNotice'
import { useWorkflowStore } from '@/stores/workflowStore'

import { approvalCopyFor } from './approvalCopy'
import { stepStatusToDisplayStatus } from './buildGraph'
import { WorkflowNodeDetailPanel } from './WorkflowNodeDetailPanel'
import { ReportGenerationProgressCard } from './components/ReportGenerationProgressCard'
import { WorkflowStatusGuide } from './components/WorkflowStatusGuide'
import { InlineApprovalCard } from './timeline/InlineApprovalCard'
import { StepTimeline } from './timeline/StepTimeline'
import { buildTimelineItems, currentTimelineNodeId } from './timeline/timelineModel'

const WorkflowFlowchart = lazy(() => import('./WorkflowFlowchart'))
const SUBSCRIBED_STATUSES = new Set([
  'EXECUTING',
  'REPORT_DRAFT',
  'REVIEW_REQUIRED',
  'DONE',
  'FAILED',
])

interface WorkflowViewProps {
  taskId: string
}

export function WorkflowView({ taskId }: WorkflowViewProps) {
  const planQuery = usePlan(taskId)
  const taskQuery = useTask(taskId)
  const startExecution = useStartExecution()
  const approveStep = useApproveStep()
  const reportProgressQuery = useReportProgress(taskId)
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [showGraph, setShowGraph] = useState(false)
  const {
    drawerOpen,
    selectedStep,
    nodeStatuses,
    eventsByNode,
    reset,
    applyEvent,
    openDrawer,
    closeDrawer,
    getNodeEvent,
  } = useWorkflowStore()
  const plan = planQuery.data
  const task = taskQuery.data

  useEffect(() => reset(taskId), [reset, taskId])

  const shouldSubscribe = Boolean(task && SUBSCRIBED_STATUSES.has(task.status))
  const refetchTask = taskQuery.refetch
  useEffect(() => {
    if (!shouldSubscribe || !plan) return
    let disposed = false
    let unsubscribe: (() => void) | undefined
    let retryDelay = 2000

    const clearReconnect = () => {
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current)
      reconnectTimer.current = null
    }
    const connect = () => {
      if (disposed) return
      clearReconnect()
      unsubscribe?.()
      unsubscribe = subscribeEvents(
        taskId,
        (event) => {
          if (disposed || event.seq <= useWorkflowStore.getState().lastSeq) return
          retryDelay = 2000
          applyEvent(event)
          if (event.status === 'waiting_user') {
            document.getElementById(`timeline-${event.node}`)?.scrollIntoView?.({ block: 'center' })
          }
          // task.blocking only exists server-side once the node waits; without a refetch the
          // approval card never receives it.
          if (
            event.status === 'waiting_user' ||
            event.status === 'completed' ||
            event.status === 'skipped' ||
            event.status === 'failed'
          ) {
            void refetchTask()
          }
        },
        {
          since: useWorkflowStore.getState().lastSeq,
          onError: () => {
            if (disposed) return
            clearReconnect()
            const delay = retryDelay
            retryDelay = Math.min(delay * 2, 30000)
            reconnectTimer.current = setTimeout(connect, delay)
          },
        },
      )
    }
    connect()
    return () => {
      disposed = true
      unsubscribe?.()
      clearReconnect()
    }
  }, [applyEvent, plan, shouldSubscribe, taskId, refetchTask])

  const waitingStep = plan?.proposed_steps.find(
    (step) => nodeStatuses[step.node_id] === 'waiting_user',
  )
  const failedStep = plan?.proposed_steps.find(
    (step) => nodeStatuses[step.node_id] === 'failed',
  )
  const selectedEvent = selectedStep ? getNodeEvent(selectedStep.node_id) : undefined
  const selectedStatus = selectedStep
    ? nodeStatuses[selectedStep.node_id] ?? stepStatusToDisplayStatus(selectedStep)
    : undefined
  const executionFinished = Boolean(task && ['REPORT_DRAFT', 'REVIEW_REQUIRED', 'DONE'].includes(task.status))
  const items = useMemo(
    () => (plan ? buildTimelineItems(plan.proposed_steps, nodeStatuses, eventsByNode, executionFinished) : []),
    [eventsByNode, executionFinished, nodeStatuses, plan],
  )
  const counts = useMemo(() => {
    const result = { completed: 0, running: 0, waiting_user: 0, failed: 0 }
    // 执行结束后（报告草稿/待确认/完成）即使漏收了 SSE 事件，也按全部完成计数。
    for (const step of plan?.proposed_steps ?? []) {
      let status = nodeStatuses[step.node_id] ?? stepStatusToDisplayStatus(step)
      if (executionFinished && (status === 'pending' || status === 'running')) status = 'completed'
      if (status in result) result[status as keyof typeof result] += 1
    }
    return result
  }, [executionFinished, nodeStatuses, plan])

  const handleStart = async () => {
    try {
      await startExecution.mutateAsync(taskId)
      toast.success('执行请求已提交，等待服务端状态确认')
      void taskQuery.refetch()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '启动执行失败')
    }
  }

  const handleApproval = async (approved: boolean, nodeId: string) => {
    try {
      await approveStep.mutateAsync({ taskId, stepId: nodeId, approved })
      toast.success(approved ? '审批已提交，等待工作流恢复' : '拒绝已提交，等待服务端确认')
      void taskQuery.refetch()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '审批失败')
    }
  }

  const planPath = routePaths.tasks.section(taskId, 'plan')
  const reportPath = routePaths.tasks.section(taskId, 'report')
  useReportReadyNotice(taskId, task?.status, reportPath)
  const canAskForReportNotice = task?.status === 'EXECUTING' && typeof Notification !== 'undefined' && Notification.permission === 'default'
  const reportReady =
    task?.status === 'REPORT_DRAFT' || task?.status === 'REVIEW_REQUIRED' || task?.status === 'DONE'
  const reportProgress = reportProgressQuery.data
  // 只有真正在生成时才显示进度卡；已暂停/失败的结果改为提示条，避免失败后
  // 界面继续出现进度条与"已用时"（问题 2a）。
  const showReportProgress =
    reportProgress?.status === 'running' || Boolean(reportProgress?.recovery)
  const showReportPaused =
    reportProgress?.status === 'needs_review' && !reportProgress?.recovery
  const reportWriterRunning = nodeStatuses.report_writer === 'running'

  return (
    <QueryState
      isLoading={planQuery.isLoading || taskQuery.isLoading}
      isError={planQuery.isError || taskQuery.isError}
      error={planQuery.error ?? taskQuery.error}
      onRetry={() => {
        void planQuery.refetch()
        void taskQuery.refetch()
      }}
      isEmpty={!plan || plan.proposed_steps.length === 0}
      loadingSkeleton={<PageSkeleton variant="timeline" />}
      emptyTitle="暂无工作流步骤"
      emptyDescription="请先完成计划审阅并批准计划。"
      emptyAction={{ label: '返回计划审阅', href: planPath }}
    >
      {plan && task && (
        <div className="mo-page-shell min-w-0 py-6">
          <WorkflowStatusGuide
            taskStatus={task.status}
            planPath={planPath}
            reportPath={reportPath}
            waitingStepTitle={waitingStep?.title}
            failedStepTitle={failedStep?.title}
            failedReason={task?.blocking?.kind === 'failure' ? ingestFailureText(task.blocking.reason_code ?? task.blocking.reason) : null}
            reportRecovery={Boolean(reportProgress?.recovery)}
            onOpenWaiting={() => waitingStep && openDrawer(waitingStep)}
            onStart={() => void handleStart()}
            startPending={startExecution.isPending}
          />

          {showReportProgress && reportProgress && (
            <div className="mt-5">
              <ReportGenerationProgressCard
                progress={reportProgress}
              />
            </div>
          )}
          {showReportPaused && reportProgress && (
            <p
              role="status"
              className="mt-5 border-l-2 border-amber-400 bg-amber-50 px-3 py-2 text-sm text-amber-900"
            >
              {reportProgress.message}
            </p>
          )}
          {reportWriterRunning && reportProgressQuery.isError && (
            <p className="mt-5 border-l-2 border-amber-400 bg-amber-50 px-3 py-2 text-sm text-amber-900">
              暂时无法读取细粒度报告进度；后台工作流仍会继续，请稍后刷新查看。
            </p>
          )}

          <div className="mt-6 flex flex-wrap items-center gap-2 border-y border-[var(--mo-line)] py-3">
            <MetricChip label="总节点" value={plan.proposed_steps.length} tone="slate" />
            <MetricChip label="已完成" value={counts.completed} tone="green" />
            {reportProgress?.recovery ? null : (
              <MetricChip label="执行中" value={counts.running} tone="blue" />
            )}
            <MetricChip label="等待确认" value={counts.waiting_user} tone="amber" />
            <MetricChip label="失败" value={counts.failed} tone="red" />
            {canAskForReportNotice && <button type="button" className="text-sm text-[var(--mo-blue)]" onClick={() => void requestReportNotifyPermission()}>完成时通知我</button>}
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="ml-auto"
              aria-pressed={showGraph}
              onClick={() => setShowGraph((open) => !open)}
            >
              {showGraph ? '收起依赖关系图' : '查看依赖关系'}
            </Button>
          </div>

          {showGraph ? (
            <Suspense fallback={<p className="text-sm">正在加载依赖关系图…</p>}>
              <section aria-label="工作流节点图" className="mo-flowchart mo-grain">
                <WorkflowFlowchart
                  steps={plan.proposed_steps}
                  nodeStatuses={nodeStatuses}
                  onSelectStep={openDrawer}
                />
              </section>
            </Suspense>
          ) : null}

          <div className="mt-5">
            <StepTimeline
              items={items}
              currentNodeId={currentTimelineNodeId(items)}
              onOpenDetail={(nodeId) => {
                const step = plan.proposed_steps.find((candidate) => candidate.node_id === nodeId)
                if (step) openDrawer(step)
              }}
              renderApproval={(item) => {
                if (!(task.blocking?.kind === 'step_approval' && (task.blocking.node == null || task.blocking.node === item.nodeId))) {
                  return null
                }
                return (
                  <InlineApprovalCard
                    copy={approvalCopyFor(task.blocking.reason_code ?? task.blocking.reason, task.blocking.reason)}
                    pending={approveStep.isPending}
                    onApprove={() => void handleApproval(true, item.nodeId)}
                    onReject={() => void handleApproval(false, item.nodeId)}
                    onOpenDetail={() => {
                      const step = plan.proposed_steps.find((candidate) => candidate.node_id === item.nodeId)
                      if (step) openDrawer(step)
                    }}
                  />
                )
              }}
            />
          </div>

          <nav className="mt-5 flex flex-wrap gap-2 border-t border-[var(--mo-line)] pt-4" aria-label="工作流导航">
            <Button asChild variant="outline"><Link to={planPath}>返回计划</Link></Button>
            {reportReady && <Button asChild><Link to={reportPath}>查看报告</Link></Button>}
          </nav>

          <SupportingDrawer
            open={drawerOpen}
            onClose={closeDrawer}
            title={selectedStep?.title ?? '节点详情'}
            technical
          >
            <WorkflowNodeDetailPanel
              step={selectedStep}
              event={selectedEvent}
              status={selectedStatus}
              onApprove={(approved) => {
                if (selectedStep) void handleApproval(approved, selectedStep.node_id)
              }}
              approving={approveStep.isPending}
              allowStepApproval={
                task.blocking?.kind === 'step_approval' &&
                (task.blocking.node == null || task.blocking.node === selectedStep?.node_id)
              }
            />
          </SupportingDrawer>
        </div>
      )}
    </QueryState>
  )
}
