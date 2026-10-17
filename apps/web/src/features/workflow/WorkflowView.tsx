import { useCallback, useEffect, useMemo, useRef } from 'react'
import {
  Background,
  Controls,
  ReactFlow,
  ReactFlowProvider,
  useEdgesState,
  useNodesInitialized,
  useNodesState,
  useReactFlow,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { subscribeEvents, useApproveStep, useStartExecution } from '@/api/events'
import { useReportProgress } from '@/api/reportV3'
import { usePlan, useTask } from '@/api/tasks'
import { ingestFailureText } from '@/lib/ingestFailure'
import { QueryState } from '@/components/common/QueryState'
import { SupportingDrawer } from '@/components/common/SupportingDrawer'
import { NodeStatusBadge } from '@/components/common/StatusBadge'
import { MetricChip, SectionRail } from '@/components/common/visual'
import { Button } from '@/components/ui/button'
import { useWorkflowStore } from '@/stores/workflowStore'

import { buildStepGraph, mergeGraphEdges, mergeGraphNodes, stepStatusToDisplayStatus } from './buildGraph'
import { StepNode } from './StepNode'
import { WorkflowNodeDetailPanel } from './WorkflowNodeDetailPanel'
import { ReportGenerationProgressCard } from './components/ReportGenerationProgressCard'
import { WorkflowStatusGuide } from './components/WorkflowStatusGuide'

const nodeTypes = { stepNode: StepNode }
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

function WorkflowCanvas({ taskId }: WorkflowViewProps) {
  const planQuery = usePlan(taskId)
  const taskQuery = useTask(taskId)
  const startExecution = useStartExecution()
  const approveStep = useApproveStep()
  const reportProgressQuery = useReportProgress(taskId)
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const {
    drawerOpen,
    selectedStep,
    nodeStatuses,
    reset,
    applyEvent,
    openDrawer,
    closeDrawer,
    getNodeEvent,
  } = useWorkflowStore()
  const plan = planQuery.data
  const task = taskQuery.data
  const { fitView } = useReactFlow()
  const nodesInitialized = useNodesInitialized({ includeHiddenNodes: true })
  const autoFittedNodeCount = useRef<number | null>(null)

  useEffect(() => reset(taskId), [reset, taskId])

  const graph = useMemo(
    () => (plan ? buildStepGraph(plan.proposed_steps, nodeStatuses) : { nodes: [], edges: [] }),
    [nodeStatuses, plan],
  )
  const [nodes, setNodes, onNodesChange] = useNodesState(graph.nodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(graph.edges)

  useEffect(() => {
    setNodes((prev) => mergeGraphNodes(prev, graph.nodes))
    setEdges((prev) => mergeGraphEdges(prev, graph.edges))
  }, [graph, setEdges, setNodes])

  useEffect(() => {
    // fitView 只在挂载时生效一次；plan 异步到达后节点被整体替换，视口不会再适配，
    // 画布可能停在容器中心之外而看起来是空的（问题 2b）。等节点测量完成后再适配
    // 一次，且每个节点数量只自动适配一次，避免覆盖用户的手动缩放与拖拽。
    if (!nodesInitialized || graph.nodes.length === 0) return
    if (autoFittedNodeCount.current === graph.nodes.length) return
    autoFittedNodeCount.current = graph.nodes.length
    void fitView({ padding: 0.24 })
  }, [fitView, graph.nodes.length, nodesInitialized])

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
          const matchingStep = plan.proposed_steps.find((step) => step.node_id === event.node)
          if (event.status === 'waiting_user' && matchingStep) {
            openDrawer(matchingStep)
          }
          // task.blocking only exists server-side once the node waits; without a refetch the
          // drawer never receives it and renders no approve button.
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
  }, [applyEvent, openDrawer, plan, shouldSubscribe, taskId, refetchTask])

  const onNodeClick = useCallback(
    (_event: React.MouseEvent, node: { id: string }) => {
      const step = plan?.proposed_steps.find((candidate) => candidate.node_id === node.id)
      if (step) openDrawer(step)
    },
    [openDrawer, plan],
  )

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
  const counts = useMemo(() => {
    const result = { completed: 0, running: 0, waiting_user: 0, failed: 0 }
    // 执行结束后（报告草稿/待确认/完成）即使漏收了 SSE 事件，也按全部完成计数。
    const executionFinished = task ? ['REPORT_DRAFT', 'REVIEW_REQUIRED', 'DONE'].includes(task.status) : false
    for (const step of plan?.proposed_steps ?? []) {
      let status = nodeStatuses[step.node_id] ?? stepStatusToDisplayStatus(step)
      if (executionFinished && (status === 'pending' || status === 'running')) status = 'completed'
      if (status in result) result[status as keyof typeof result] += 1
    }
    return result
  }, [nodeStatuses, plan, task])

  const handleStart = async () => {
    try {
      await startExecution.mutateAsync(taskId)
      toast.success('执行请求已提交，等待服务端状态确认')
      void taskQuery.refetch()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '启动执行失败')
    }
  }

  const handleApproval = async (approved: boolean) => {
    if (!selectedStep) return
    try {
      await approveStep.mutateAsync({ taskId, stepId: selectedStep.node_id, approved })
      toast.success(approved ? '审批已提交，等待工作流恢复' : '拒绝已提交，等待服务端确认')
      void taskQuery.refetch()
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '审批失败')
    }
  }

  const planPath = routePaths.tasks.section(taskId, 'plan')
  const reportPath = routePaths.tasks.section(taskId, 'report')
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

          <div className="mt-6 flex flex-wrap gap-2 border-y border-[var(--mo-line)] py-3">
            <MetricChip label="总节点" value={plan.proposed_steps.length} tone="slate" />
            <MetricChip label="已完成" value={counts.completed} tone="green" />
            {reportProgress?.recovery ? null : (
              <MetricChip label="执行中" value={counts.running} tone="blue" />
            )}
            <MetricChip label="等待确认" value={counts.waiting_user} tone="amber" />
            <MetricChip label="失败" value={counts.failed} tone="red" />
          </div>

          <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,1fr)_18rem]">
            <section className="hidden min-h-[34rem] overflow-hidden border border-[var(--mo-line)] lg:block" aria-label="工作流节点图">
              <ReactFlow
                nodes={nodes}
                edges={edges}
                onNodesChange={onNodesChange}
                onEdgesChange={onEdgesChange}
                onNodeClick={onNodeClick}
                nodeTypes={nodeTypes}
                fitView
                fitViewOptions={{ padding: 0.24 }}
                minZoom={0.55}
                maxZoom={1.35}
                proOptions={{ hideAttribution: true }}
              >
                <Background gap={18} size={1} />
                <Controls />
              </ReactFlow>
            </section>

            <aside className="border-l border-blue-200 pl-4">
              <p className="text-xs font-medium text-[var(--mo-ink-muted)]">步骤列表</p>
              <SectionRail
                items={plan.proposed_steps.map((step) => {
                  const status = nodeStatuses[step.node_id] ?? stepStatusToDisplayStatus(step)
                  return {
                    id: step.node_id,
                    label: step.title,
                    status,
                    description: <NodeStatusBadge status={status} className="mt-1" />,
                    onClick: () => openDrawer(step),
                  }
                })}
              />
            </aside>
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
              onApprove={(approved) => void handleApproval(approved)}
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

export function WorkflowView(props: WorkflowViewProps) {
  return (
    <ReactFlowProvider>
      <WorkflowCanvas {...props} />
    </ReactFlowProvider>
  )
}
