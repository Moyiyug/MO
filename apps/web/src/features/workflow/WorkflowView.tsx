import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { GitFork, ListTree } from 'lucide-react'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { MOError } from '@/api/client'
import { subscribeEvents, useApproveStep, useStartExecution } from '@/api/events'
import { reportV3Keys, useReportProgress } from '@/api/reportV3'
import { usePlan, useTask } from '@/api/tasks'
import { ingestFailureText } from '@/lib/ingestFailure'
import { PageSkeleton } from '@/components/common/PageSkeleton'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { QueryState } from '@/components/common/QueryState'
import { SupportingDrawer } from '@/components/common/SupportingDrawer'
import { requestReportNotifyPermission, useReportReadyNotice } from '@/features/tasks/useReportReadyNotice'
import { useWorkflowStore } from '@/stores/workflowStore'

import { approvalCopyFor, approvalExplanations } from './approvalCopy'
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
  const queryClient = useQueryClient()
  const planQuery = usePlan(taskId)
  const taskQuery = useTask(taskId)
  const startExecution = useStartExecution()
  const approveStep = useApproveStep()
  const reportProgressQuery = useReportProgress(taskId)
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [showGraph, setShowGraph] = useState(false)
  const [action, setAction] = useState<{
    key: string
    state: 'pending' | 'accepted' | 'unknown' | 'submit-error' | 'conflict'
  } | null>(null)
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
  const planId = plan?.id
  useEffect(() => {
    if (!shouldSubscribe || !planId) return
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
          if (disposed || event.task_id !== taskId || event.seq <= useWorkflowStore.getState().lastSeq) return
          retryDelay = 2000
          applyEvent(event)
          if (event.node === 'report_writer') {
            void queryClient.invalidateQueries({ queryKey: reportV3Keys.progress(taskId) })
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
            reconnectTimer.current = setTimeout(() => {
              void refetchTask()
              connect()
            }, delay)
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
  }, [applyEvent, planId, queryClient, shouldSubscribe, taskId, refetchTask])

  const stepBlock = task?.status === 'EXECUTING' && task.blocking?.kind === 'step_approval' ? task.blocking : null
  const waitingStep = stepBlock
    ? plan?.proposed_steps.find((step) => stepBlock.node
      ? step.node_id === stepBlock.node
      : nodeStatuses[step.node_id] === 'waiting_user')
    : undefined
  const workflowStatuses = useMemo(() => {
    if (!waitingStep) return nodeStatuses
    return { ...nodeStatuses, [waitingStep.node_id]: 'waiting_user' as const }
  }, [nodeStatuses, waitingStep])
  const failedStep = plan?.proposed_steps.find(
    (step) => nodeStatuses[step.node_id] === 'failed',
  )
  const executionFinished = Boolean(task && ['REPORT_DRAFT', 'REVIEW_REQUIRED', 'DONE', 'FAILED'].includes(task.status))
  const rawSelectedEvent = selectedStep ? getNodeEvent(selectedStep.node_id) : undefined
  const selectedEvent = rawSelectedEvent && executionFinished ? { ...rawSelectedEvent, next_action: null } : rawSelectedEvent
  const items = useMemo(
    () => (plan ? buildTimelineItems(plan.proposed_steps, workflowStatuses, eventsByNode, executionFinished) : []),
    [eventsByNode, executionFinished, plan, workflowStatuses],
  )
  const itemStatuses = useMemo(() => Object.fromEntries(items.map((item) => [item.nodeId, item.status])), [items])
  const unconfirmedNodeIds = useMemo(() => items.filter((item) => item.statusUnconfirmed).map((item) => item.nodeId), [items])
  const currentItem = items.find((item) => item.nodeId === currentTimelineNodeId(items))
  const selectedStatus = selectedStep ? itemStatuses[selectedStep.node_id] ?? stepStatusToDisplayStatus(selectedStep) : undefined
  const counts = useMemo(() => {
    const result = { completed: 0, running: 0, waiting_user: 0, failed: 0 }
    for (const { status } of items) {
      if (status in result) result[status as keyof typeof result] += 1
    }
    return result
  }, [items])

  const startKey = `${taskId}:${planId}:start:${task?.execution_context?.interrupt_id ?? ''}`
  const approvalKey = waitingStep && stepBlock
    ? `${taskId}:${planId}:${waitingStep.node_id}:${stepBlock.interrupt_id ?? stepBlock.since ?? ''}:${stepBlock.approval_scope?.fingerprint ?? ''}`
    : null
  const activeAction = action?.key === approvalKey || (task?.status === 'PLAN_APPROVED' && action?.key === startKey)
    ? action : null
  const actionLocked = Boolean(activeAction && activeAction.state !== 'submit-error')
  const canApprove = Boolean(waitingStep && itemStatuses[waitingStep.node_id] === 'waiting_user' && !taskQuery.isError && !planQuery.isError)
  const approvalScope = stepBlock?.approval_scope
  const approvalAction = approvalScope ? ({ smoke_test: '运行冒烟测试', repo_clone: '下载仓库', embedding_cache: '检查本地模型缓存', repo_ingest_retry: '重新生成仓库卡', index_expansion: '增加索引额度', repo_ingest_window: '继续仓库摄取' })[approvalScope.action] : undefined
  const approvalUnavailable = !stepBlock?.interrupt_id || !approvalScope || stepBlock.node !== waitingStep?.node_id
  const actionError = (key: string, error: unknown) => {
    const state = error instanceof MOError && error.status > 0 && error.status < 500
      ? (error.status === 409 ? 'conflict' : 'submit-error')
      : 'unknown'
    setAction({ key, state })
  }

  const handleStart = async () => {
    if (actionLocked || taskQuery.isError || planQuery.isError || task?.status !== 'PLAN_APPROVED') return
    setAction({ key: startKey, state: 'pending' })
    try {
      const context = task.execution_context
      await startExecution.mutateAsync(context ? { taskId, context } : taskId)
      setAction({ key: startKey, state: 'accepted' })
      void taskQuery.refetch()
    } catch (error) {
      actionError(startKey, error)
    }
  }

  const handleApproval = async (approved: boolean, nodeId: string) => {
    if (!approvalKey || !canApprove || actionLocked || (approved && approvalUnavailable)) return
    setAction({ key: approvalKey, state: 'pending' })
    try {
      await approveStep.mutateAsync({ taskId, stepId: nodeId, approved,
        interruptId: stepBlock?.interrupt_id, approvalFingerprint: approvalScope?.fingerprint })
      toast.success(approved ? '审批已提交，等待工作流恢复' : '拒绝已提交，等待服务端确认')
      setAction({ key: approvalKey, state: 'accepted' })
      void taskQuery.refetch()
    } catch (error) {
      actionError(approvalKey, error)
    }
  }

  const planPath = routePaths.tasks.section(taskId, 'plan')
  const reportPath = routePaths.tasks.section(taskId, 'report')
  useReportReadyNotice(taskId, task?.status, reportPath)
  const canAskForReportNotice = task?.status === 'EXECUTING' && typeof Notification !== 'undefined' && Notification.permission === 'default'
  const reportProgress = reportProgressQuery.data
  // 只有真正在生成时才显示进度卡；已暂停/失败的结果改为提示条，避免失败后
  // 界面继续出现进度条与"已用时"（问题 2a）。
  const recoveryResumeReady = task?.status === 'PLAN_APPROVED' && Boolean(task.execution_context)
  const reportRecovery = !recoveryResumeReady && (task?.blocking?.kind === 'report_recovery' || Boolean(reportProgress?.recovery))
  const showReportProgress = !recoveryResumeReady && (reportProgress?.status === 'running' || Boolean(reportProgress?.recovery))
  const showReportPaused =
    reportProgress?.status === 'needs_review' && !reportProgress?.recovery
  const reportWriterRunning = itemStatuses.report_writer === 'running'
  const approvalCopy = stepBlock && approvalCopyFor(stepBlock.reason_code ?? stepBlock.reason, stepBlock.reason)
  const approvalExplanation = waitingStep ? approvalExplanations([
    approvalCopy?.why,
    eventsByNode[waitingStep.node_id]?.input_summary,
    stepBlock?.reason !== approvalCopy?.why && stepBlock?.reason_code !== stepBlock?.reason
      && stepBlock?.reason && !/^[A-Z0-9_]+$/.test(stepBlock.reason) ? stepBlock.reason : null,
    stepBlock?.required_action,
    eventsByNode[waitingStep.node_id]?.next_action,
  ]).filter((value) => value !== waitingStep.title) : []
  const progressUnavailable = (reportWriterRunning || reportRecovery) && reportProgressQuery.isError

  return (
    <QueryState
      isLoading={planQuery.isLoading || taskQuery.isLoading}
      isError={planQuery.isError || taskQuery.isError}
      error={planQuery.error ?? taskQuery.error}
      hasData={Boolean(task && plan)}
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
        <div className="m3-fixed-task-content m3-task-workflow min-w-0">
          <WorkflowStatusGuide
            taskStatus={task.status}
            planPath={planPath}
            reportPath={reportPath}
            currentStepTitle={currentItem?.title}
            failedStepTitle={failedStep?.title}
            failedReason={task?.blocking?.kind === 'failure' ? ingestFailureText(task.blocking.reason_code ?? task.blocking.reason) : null}
            reportRecovery={reportRecovery}
            onStart={() => void handleStart()}
            startPending={actionLocked || startExecution.isPending || taskQuery.isError || planQuery.isError}
            counts={{ total: plan.proposed_steps.length, ...counts }}
            hideRunning={Boolean(reportProgress?.recovery)}
            notices={[
              ...(showReportPaused && reportProgress?.message ? [reportProgress.message] : []),
            ]}
          >
            {progressUnavailable && <ActionFeedback
              state="stale"
              description="暂时无法读取细粒度报告进度，仍显示已知的工作流状态。"
              action={<button type="button" className="m3-btn m3-btn--outlined" onClick={() => void reportProgressQuery.refetch()}>重新读取报告进度</button>}
            />}
            {activeAction && <ActionFeedback
              state={activeAction.state === 'accepted' ? 'waiting' : activeAction.state}
              title={activeAction.state === 'accepted' ? '请求已提交，等待服务端确认' : undefined}
              description={activeAction.state === 'unknown' ? '暂时无法确认请求是否已接收。请核对当前状态。' : undefined}
              action={['accepted', 'unknown', 'conflict'].includes(activeAction.state) && (
                <button type="button" className="m3-btn m3-btn--outlined" onClick={async () => {
                  const latest = await refetchTask()
                  if (latest.isSuccess && activeAction.state === 'conflict') setAction(null)
                }}>核对状态</button>
              )}
            />}
            {waitingStep && canApprove && approvalCopy && (
              <InlineApprovalCard
                copy={approvalCopy}
                heading={approvalAction === waitingStep.title ? null : approvalAction}
                showWhy={false}
                pending={actionLocked || approveStep.isPending}
                approvalUnavailable={approvalUnavailable}
                onApprove={() => void handleApproval(true, waitingStep.node_id)}
                onReject={() => void handleApproval(false, waitingStep.node_id)}
                onOpenDetail={() => openDrawer(waitingStep)}
              >
                <div className="m3-task-approval-scope">
                  {approvalExplanation.map((value) => <p key={value}>{value}</p>)}
                  {approvalScope && <>
                    <ul aria-label="此次授权的完整对象">
                      {approvalScope.targets.map((target, index) => <li key={index}>
                        <p>{target.repo_url}</p>
                        {target.command && <pre className="m3-task-approval-command"><code>{target.command}</code></pre>}
                        {target.chunks_added != null && <p>增加 {target.chunks_added} 个分块；增加 {target.seconds_added} 秒</p>}
                        {(target.attempt_id || target.input_fingerprint || target.reason_code) && <details><summary>批准对象标识</summary>
                          {target.reason_code && <p>原因代码：{target.reason_code}</p>}
                          {target.attempt_id && <p>尝试：{target.attempt_id}</p>}
                          {target.input_fingerprint && <p>输入：{target.input_fingerprint}</p>}
                        </details>}
                      </li>)}
                    </ul>
                    <p>{approvalScope.consequences}</p>
                  </>}
                  {approvalUnavailable && <p>{stepBlock?.approval_unavailable_reason ?? '服务端尚未提供此次待运行的完整命令或授权对象，当前只能拒绝这项请求，或前往计划页重新规划。'}</p>}
                </div>
              </InlineApprovalCard>
            )}
          </WorkflowStatusGuide>

          {showReportProgress && reportProgress && (
            <div>
              <ReportGenerationProgressCard
                progress={reportProgress}
                stale={reportProgressQuery.isError || taskQuery.isError || !reportRecovery}
                onRefresh={async () => {
                  const [progress, task] = await Promise.all([reportProgressQuery.refetch(), refetchTask()])
                  return progress.isSuccess && task.isSuccess
                }}
              />
            </div>
          )}
          <section className="m3-panel m3-flow" aria-label="工作流步骤与依赖">
            <header className="m3-task-flow-tools">
              <h2>{showGraph ? '步骤依赖' : '执行步骤'}</h2>
              <div className="m3-fixed-task-actions">
                {canAskForReportNotice && (
                  <button type="button" className="m3-btn m3-btn--text" onClick={() => void requestReportNotifyPermission()}>
                    完成时通知我
                  </button>
                )}
                <button
                  type="button"
                  className="m3-btn m3-btn--tonal m3-task-graph-switch"
                  aria-pressed={showGraph}
                  onClick={() => setShowGraph((open) => !open)}
                >
                  {showGraph ? <ListTree aria-hidden="true" /> : <GitFork aria-hidden="true" />}
                  {showGraph ? '收起依赖关系图' : '查看依赖关系'}
                </button>
              </div>
            </header>
            {showGraph ? (
              <Suspense fallback={<p className="m3-control-text">正在加载依赖关系图…</p>}>
                <section aria-label="工作流节点图" className="mo-flowchart">
                  <WorkflowFlowchart
                    steps={plan.proposed_steps}
                    nodeStatuses={itemStatuses}
                    unconfirmedNodeIds={unconfirmedNodeIds}
                    onSelectStep={openDrawer}
                  />
                </section>
              </Suspense>
            ) : (
              <StepTimeline
                items={items}
                currentNodeId={currentItem?.nodeId ?? null}
                onOpenDetail={(nodeId) => {
                  const step = plan.proposed_steps.find((candidate) => candidate.node_id === nodeId)
                  if (step) openDrawer(step)
                }}
              />
            )}
          </section>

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
              statusUnconfirmed={selectedStep ? unconfirmedNodeIds.includes(selectedStep.node_id) : false}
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
