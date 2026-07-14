import { useCallback, useEffect, useMemo, useRef } from 'react'
import { useParams } from 'react-router-dom'
import {
  Background,
  Controls,
  ReactFlow,
  ReactFlowProvider,
  useNodesState,
  useEdgesState,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { subscribeEvents, useApproveStep, useStartExecution } from '@/api/events'
import { usePlan, useTask } from '@/api/tasks'
import {
  NodeStatusBadge,
  TaskStatusBadge,
} from '@/components/common/StatusBadge'
import { QueryState } from '@/components/common/QueryState'
import { StatusGuide } from '@/components/common/StatusGuide'
import {
  PageLayout,
  PrimaryWorkArea,
  SupportingPanel,
  SecondaryNavigation,
} from '@/components/common/InfoHierarchy'
import { SupportingDrawer } from '@/components/common/SupportingDrawer'
import { EvidenceSummary } from '@/components/common/EvidenceSummary'
import { PageCommandBar } from '@/components/common/PageCommandBar'
import { MetricChip, SectionRail } from '@/components/common/visual'
import { PageOrnamentField } from '@/components/common/visual/PageOrnamentField'
import { FlowOrnamentBackdrop } from '@/components/common/visual/FlowOrnamentBackdrop'
import { InteractiveWaitingGuide } from '@/components/common/visual/InteractiveWaitingGuide'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { buildStepGraph, stepStatusToDisplayStatus } from '@/features/workflow/buildGraph'
import { StepNode } from '@/features/workflow/StepNode'
import { WorkflowNodeDetailPanel } from '@/features/workflow/WorkflowNodeDetailPanel'
import { useWorkflowStore } from '@/stores/workflowStore'
import { WAITING_USER_TASK_STATUSES } from '@/types/enums'
import {
  PAGE_GUIDE_COPY,
  CTA_COPY,
} from '@/lib/uiCopy'

const nodeTypes = { stepNode: StepNode }

const EXECUTION_STATUSES = new Set([
  'EXECUTING',
  'REPORT_DRAFT',
  'REVIEW_REQUIRED',
  'DONE',
  'FAILED',
])

/** P-003 Workflow — SSE 实时节点图 */
function WorkflowCanvas() {
  const { taskId } = useParams<{ taskId: string }>()
  const planPath = taskId
    ? routePaths.tasks.section(taskId, 'plan')
    : routePaths.tasks.list()
  const reportPath = taskId
    ? routePaths.tasks.section(taskId, 'report')
    : routePaths.tasks.list()
  const taskListPath = routePaths.tasks.list()
  const { data: plan, isLoading, isError, error, refetch } = usePlan(taskId)
  const { data: task, refetch: refetchTask } = useTask(taskId)

  const startExecution = useStartExecution()
  const approveStep = useApproveStep()

  const {
    drawerOpen,
    selectedStep,
    nodeStatuses,
    lastSeq,
    selectStep,
    openDrawer,
    closeDrawer,
    reset,
    applyEvent,
    getNodeEvent,
  } = useWorkflowStore()

  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => {
    if (taskId) reset(taskId)
  }, [taskId, reset])

  const graph = useMemo(
    () =>
      plan
        ? buildStepGraph(plan.proposed_steps, nodeStatuses)
        : { nodes: [], edges: [] },
    [plan, nodeStatuses],
  )

  const [nodes, setNodes, onNodesChange] = useNodesState(graph.nodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(graph.edges)

  useEffect(() => {
    setNodes(graph.nodes)
    setEdges(graph.edges)
  }, [graph, setNodes, setEdges])

  const shouldSubscribe =
    task && EXECUTION_STATUSES.has(task.status) && Boolean(taskId)

  useEffect(() => {
    if (!shouldSubscribe || !taskId) return

    let unsubscribe: (() => void) | null = null
    let disposed = false
    let since = useWorkflowStore.getState().lastSeq
    const clearReconnectTimer = () => {
      if (reconnectTimer.current) {
        clearTimeout(reconnectTimer.current)
        reconnectTimer.current = null
      }
    }

    const connect = () => {
      if (disposed) return
      clearReconnectTimer()
      unsubscribe?.()
      unsubscribe = subscribeEvents(
        taskId,
        (event) => {
          if (disposed) return
          applyEvent(event)
          since = event.seq
          const latestStatuses = useWorkflowStore.getState().nodeStatuses
          const allStepsSettled =
            plan?.proposed_steps.every(
              (s) =>
                s.status === 'skipped' ||
                latestStatuses[s.node_id] === 'completed' ||
                latestStatuses[s.node_id] === 'skipped',
            ) ?? false
          if (
            (event.status === 'completed' || event.status === 'skipped') &&
            allStepsSettled
          ) {
            void refetchTask()
          }
          if (event.status === 'failed') {
            void refetchTask()
          }
        },
        {
          since,
          onError: () => {
            if (disposed) return
            clearReconnectTimer()
            reconnectTimer.current = setTimeout(connect, 2000)
          },
        },
      )
    }

    connect()

    return () => {
      disposed = true
      unsubscribe?.()
      clearReconnectTimer()
    }
  }, [shouldSubscribe, taskId, applyEvent, refetchTask, plan])

  useEffect(() => {
    if (task?.status === 'REPORT_DRAFT') {
      void refetchTask()
    }
  }, [lastSeq, task?.status, refetchTask])

  const onNodeClick = useCallback(
    (_: React.MouseEvent, node: { id: string }) => {
      const step = plan?.proposed_steps.find((s) => s.node_id === node.id)
      if (step) selectStep(step)
    },
    [plan, selectStep],
  )

  const selectedEvent = selectedStep ? getNodeEvent(selectedStep.node_id) : undefined
  const workflowStatusCounts = useMemo(() => {
    const counts = {
      total: plan?.proposed_steps.length ?? 0,
      completed: 0,
      running: 0,
      waiting_user: 0,
      failed: 0,
      skipped: 0,
    }

    for (const step of plan?.proposed_steps ?? []) {
      const status =
        nodeStatuses[step.node_id] ??
        stepStatusToDisplayStatus(step)
      if (status === 'completed') {
        counts.completed += 1
      } else if (status === 'running') {
        counts.running += 1
      } else if (status === 'waiting_user') {
        counts.waiting_user += 1
      } else if (status === 'failed') {
        counts.failed += 1
      } else if (status === 'skipped') {
        counts.skipped += 1
      }
    }

    return counts
  }, [nodeStatuses, plan])
  const waitingStep = plan?.proposed_steps.find(
    (s) => nodeStatuses[s.node_id] === 'waiting_user',
  )
  const failedStep = plan?.proposed_steps.find(
    (s) => nodeStatuses[s.node_id] === 'failed',
  )
  const runningStep = plan?.proposed_steps.find(
    (s) => nodeStatuses[s.node_id] === 'running',
  )
  const nextPendingStep = plan?.proposed_steps.find(
    (s) => !nodeStatuses[s.node_id] || nodeStatuses[s.node_id] === 'pending',
  )
  const isPlanWaitingUser =
    task && WAITING_USER_TASK_STATUSES.includes(task.status)

  const handleStart = async () => {
    if (!taskId) return
    try {
      await startExecution.mutateAsync(taskId)
      toast.success('执行已启动')
      void refetchTask()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '启动失败')
    }
  }

  const handleStepApprove = async (approved: boolean) => {
    if (!taskId || !selectedStep) return
    try {
      await approveStep.mutateAsync({
        taskId,
        stepId: selectedStep.node_id,
        approved,
      })
      toast.success(approved ? '步骤已批准' : '步骤已拒绝')
      if (!approved) void refetchTask()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '操作失败')
    }
  }

  // ── StatusGuide 推导 ───────────────────────────────────────
  const guide = PAGE_GUIDE_COPY.workflow
  let blockReason: string | undefined
  if (isPlanWaitingUser) {
    blockReason = '计划阶段尚未完成，请返回计划审阅页完成澄清或批准。'
  } else if (waitingStep) {
    blockReason = `节点「${waitingStep.title}」需要你的审批才能继续。`
  } else if (task?.status === 'FAILED') {
    blockReason = failedStep
      ? `节点「${failedStep.title}」执行失败，请查看详情日志。`
      : '任务执行失败，请查看节点日志或返回计划页重规划。'
  }

  return (
    <QueryState
      isLoading={isLoading}
      isError={isError}
      error={error}
      onRetry={() => void refetch()}
      isEmpty={!plan || plan.proposed_steps.length === 0}
      emptyTitle="暂无工作流步骤"
      emptyDescription="请先完成计划审阅并批准计划。"
      emptyAction={{ label: '返回计划审阅', href: planPath }}
    >
      {plan && task && (
        <div className="relative">
          <PageOrnamentField scene="workflow" />
          <div className="mo-page-content-layer mo-page-shell">
          <StatusGuide
            title={guide.title}
            whatNow={guide.whatNow}
            blockReason={blockReason}
            severity={task.status === 'FAILED' ? 'blocked' : blockReason ? 'warning' : undefined}
            ornament="research-flow"
            ornamentLabel={false}
            primaryAction={
              isPlanWaitingUser
                ? { label: '返回计划审阅', href: planPath }
                : waitingStep
                  ? {
                      label: guide.primaryAction,
                      onClick: () => waitingStep && openDrawer(waitingStep),
                    }
                  : task.status === 'FAILED'
                    ? { label: '返回计划', href: planPath }
                  : task.status === 'PLAN_APPROVED'
                    ? { label: '开始执行', onClick: handleStart }
                    : task.status === 'REPORT_DRAFT' || task.status === 'REVIEW_REQUIRED' || task.status === 'DONE'
                      ? { label: CTA_COPY.viewReport, href: reportPath }
                    : undefined
            }
            secondaryActions={
              task.status === 'FAILED'
                ? [{ label: CTA_COPY.backToHistory, href: taskListPath }]
                : undefined
            }
            statusBadge={<TaskStatusBadge status={task.status} />}
          />

          <PageLayout ratio="3:1">
            <PrimaryWorkArea title="执行工作流">
              <WorkflowStatusStrip counts={workflowStatusCounts} />

              <Card className="lg:hidden">
                <CardHeader className="pb-2">
                  <CardTitle className="text-base">移动端时间线</CardTitle>
                  <CardDescription>点开步骤可查看输入、输出、证据、日志与审批动作。</CardDescription>
                </CardHeader>
                <CardContent>
                  <SectionRail
                    items={plan.proposed_steps.map((s) => {
                      const status =
                        nodeStatuses[s.node_id] ??
                        stepStatusToDisplayStatus(s)
                      return {
                        id: s.node_id,
                        label: s.title,
                        status,
                        description: (
                          <NodeStatusBadge status={status} className="mt-1" />
                        ),
                        onClick: () => openDrawer(s),
                      }
                    })}
                  />
                </CardContent>
              </Card>

              <Card className="hidden lg:block">
                <CardHeader className="pb-2">
                  <CardTitle className="text-base">节点图</CardTitle>
                  <CardDescription>点击节点查看详情与审批</CardDescription>
                </CardHeader>
                <CardContent className="mo-flow-container relative h-[560px] overflow-hidden p-0">
                  <FlowOrnamentBackdrop
                    total={workflowStatusCounts.total}
                    completed={workflowStatusCounts.completed}
                    running={workflowStatusCounts.running}
                    waitingUser={workflowStatusCounts.waiting_user}
                  />
                  <ReactFlow
                    className="relative z-10"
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
                </CardContent>
              </Card>
            </PrimaryWorkArea>

            {/* 辅助面板：执行进度 + 节点详情 */}
            <SupportingPanel title="执行状态" className="hidden lg:block">
              <div className="max-h-[28rem] space-y-2 overflow-y-auto pr-1">
                <SectionRail
                  items={plan.proposed_steps.map((s) => {
                    const status =
                      nodeStatuses[s.node_id] ??
                      stepStatusToDisplayStatus(s)
                    return {
                      id: s.node_id,
                      label: s.title,
                      status,
                      description: (
                        <NodeStatusBadge status={status} className="mt-1" />
                      ),
                      onClick: () => {
                        const step = plan.proposed_steps.find((p) => p.node_id === s.node_id)
                        if (step) selectStep(step)
                      },
                    }
                  })}
                />
              </div>

              {runningStep && (
                <div className="mt-4">
                  <InteractiveWaitingGuide
                    title="MO 正在推进调研"
                    description="当前节点完成后，工作流会自动进入下一步。"
                    currentStep={runningStep.title}
                    nextStep={nextPendingStep?.title}
                    ornament="hand"
                  />
                </div>
              )}

              <div className="mt-4 border-t pt-4">
                <WorkflowNodeDetailPanel
                  step={selectedStep}
                  event={selectedEvent}
                  status={selectedStep ? (nodeStatuses[selectedStep.node_id] ?? stepStatusToDisplayStatus(selectedStep)) : undefined}
                  onApprove={handleStepApprove}
                  approving={approveStep.isPending}
                />
              </div>

              {selectedEvent?.evidence_ids && selectedEvent.evidence_ids.length > 0 && (
                <div className="mt-4">
                  <EvidenceSummary evidenceIds={selectedEvent.evidence_ids} />
                </div>
              )}
            </SupportingPanel>
          </PageLayout>

          <PageCommandBar
            position="top"
            title="工作流操作"
            description="主行动在页面顶部；这里保留跨页和恢复入口。"
            secondary={[
              { label: '重规划', href: planPath },
              { label: '返回计划', href: planPath },
              { label: CTA_COPY.backToHistory, href: taskListPath },
            ]}
          />

          <SecondaryNavigation
            items={[
              ...(task.status === 'REPORT_DRAFT' || task.status === 'REVIEW_REQUIRED' || task.status === 'DONE'
                ? [{ label: CTA_COPY.viewReport, href: reportPath }]
                : []),
            ]}
            backTo={{ label: CTA_COPY.backToHistory, href: taskListPath }}
          />

          {/* 节点详情 Drawer — 复用 WorkflowNodeDetailPanel */}
          <SupportingDrawer
            open={drawerOpen}
            onClose={closeDrawer}
            title={selectedStep?.title ?? '节点详情'}
            technical
          >
            <WorkflowNodeDetailPanel
              step={selectedStep}
              event={selectedEvent}
              status={selectedStep ? (nodeStatuses[selectedStep.node_id] ?? stepStatusToDisplayStatus(selectedStep)) : undefined}
              onApprove={handleStepApprove}
              approving={approveStep.isPending}
            />
          </SupportingDrawer>
        </div>
        </div>
      )}
    </QueryState>
  )
}

interface WorkflowStatusCounts {
  total: number
  completed: number
  running: number
  waiting_user: number
  failed: number
  skipped: number
}

function WorkflowStatusStrip({ counts }: { counts: WorkflowStatusCounts }) {
  return (
    <Card>
      <CardContent className="flex flex-wrap gap-2 pt-4">
        <MetricChip label="总节点" value={counts.total} tone="slate" />
        <MetricChip label="completed" value={counts.completed} tone="green" />
        <MetricChip label="running" value={counts.running} tone="blue" />
        <MetricChip label="waiting_user" value={counts.waiting_user} tone="amber" />
        <MetricChip label="failed" value={counts.failed} tone="red" />
        <MetricChip label="skipped" value={counts.skipped} tone="slate" />
      </CardContent>
    </Card>
  )
}

export function WorkflowPage() {
  return (
    <ReactFlowProvider>
      <WorkflowCanvas />
    </ReactFlowProvider>
  )
}
