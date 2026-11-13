import { NodeStatusBadge } from '@/components/common/StatusBadge'
import { EvidenceSummary } from '@/components/common/EvidenceSummary'
import { VisualGuideCard } from '@/components/common/visual/VisualGuideCard'
import { Button } from '@/components/ui/button'
import { NODE_TYPE_COPY, RISK_LEVEL_COPY } from '@/lib/uiCopy'
import type { PlanStep } from '@/types/plan'
import type { NodeEvent } from '@/types/events'
import type { NodeStatus } from '@/types/enums'

import { elapsedPhase, formatElapsed, useElapsed } from './useElapsed'

export interface WorkflowNodeDetailPanelProps {
  step: PlanStep | null
  event?: NodeEvent
  status?: NodeStatus
  statusUnconfirmed?: boolean
  onApprove?: (approved: boolean) => void
  approving?: boolean
  /** True only when this node has a step-approval interrupt. Report recovery uses another panel. */
  allowStepApproval?: boolean
}

export function WorkflowNodeDetailPanel({
  step,
  event,
  status,
  statusUnconfirmed = false,
  onApprove,
  approving,
  allowStepApproval = false,
}: WorkflowNodeDetailPanelProps) {
  const elapsed = useElapsed(elapsedPhase(status), step?.node_id)

  if (!step) {
    return (
      <VisualGuideCard
        eyebrow="node detail"
        title="选择一个节点查看进展"
        description="点击流程图中的节点，可以查看当前步骤在做什么、输出、证据和日志。"
        ornament="hand"
        steps={['点击节点', '查看状态与日志', '需要审批时在这里操作']}
      />
    )
  }

  const nodeTypeCopy = NODE_TYPE_COPY[step.tool]
  const riskCopy = RISK_LEVEL_COPY[step.risk_level]
  const currentStatus = status ?? (step.status === 'skipped' ? 'skipped' as const : 'pending' as const)

  return (
    <div className="space-y-4">
      <section className="space-y-2 m3-sheet-card m3-sheet-card--tinted">
        <p className="m3-sheet-label">该步骤在做什么</p>
        <p className="break-words text-sm text-muted-foreground">{step.description}</p>
      </section>

      <section className="space-y-2 m3-sheet-card">
        <p className="m3-sheet-label">当前状态</p>
        {statusUnconfirmed ? <>
          <span className="m3-badge">状态未确认</span>
          <p className="text-sm text-muted-foreground">执行已结束，未收到此步骤的最终状态。</p>
        </> : <NodeStatusBadge status={currentStatus} />}
        {elapsed !== null && (
          <p className="text-xs text-m3-primary" data-testid="drawer-elapsed">
            已运行 {formatElapsed(elapsed)}
            {step.node_id === 'repo_ingest' && '（大仓库克隆和建索引需要几分钟，日志会定时刷新进度）'}
          </p>
        )}
        {event?.created_at && (
          <p className="text-xs text-muted-foreground">
            最近更新：{new Date(event.created_at).toLocaleString('zh-CN', { hour12: false })}
          </p>
        )}
      </section>

      <dl className="grid grid-cols-[5rem_minmax(0,1fr)] gap-2 m3-sheet-card text-sm">
        <dt className="text-muted-foreground">工具</dt>
        <dd className="min-w-0 break-words" title={step.tool}>
          {nodeTypeCopy?.label ?? step.tool}
        </dd>
        <dt className="text-muted-foreground">风险</dt>
        <dd className="min-w-0 break-words" title={step.risk_level}>
          {riskCopy?.label ?? step.risk_level}
        </dd>
        <dt className="text-muted-foreground">需审批</dt>
        <dd>
          {step.requires_approval
            ? '是（计划内审批）'
            : currentStatus === 'waiting_user'
              ? '是（本次运行中触发）'
              : '否（大仓库建索引等情况运行时才会请求批准）'}
        </dd>
      </dl>

      {event?.input_summary && (
        <section className="space-y-1 m3-sheet-card">
          <p className="m3-sheet-label">输入摘要</p>
          <p className="break-words text-sm text-muted-foreground">{event.input_summary}</p>
        </section>
      )}

      {event?.output_summary && (
        <section className="space-y-1 m3-sheet-card">
          <p className="m3-sheet-label">输出摘要</p>
          <p className="break-words text-sm text-muted-foreground">{event.output_summary}</p>
        </section>
      )}

      {event && (
        <section className="m3-sheet-card">
          <p className="m3-sheet-label mb-2">证据</p>
          <EvidenceSummary evidenceIds={event.evidence_ids ?? []} />
        </section>
      )}

      {event?.logs && event.logs.length > 0 && (
        <section className="m3-sheet-card">
          <p className="m3-sheet-label">日志</p>
          <ul className="mo-log-surface mt-2 max-h-48 list-inside list-disc space-y-1 overflow-y-auto rounded-lg bg-m3-surface-container-low p-3 pr-1 text-xs text-muted-foreground">
            {event.logs.map((log) => (
              <li key={log} className="break-words">{log}</li>
            ))}
          </ul>
        </section>
      )}

      {event?.error_message && (
        <section className="m3-sheet-card m3-sheet-card--error">
          <p className="text-xs font-medium text-m3-on-error-container">错误摘要</p>
          <p className="mt-1 max-h-40 overflow-y-auto break-words text-sm text-m3-on-error-container">
            {event.error_message}
          </p>
        </section>
      )}

      {event?.next_action && (
        <section className="m3-sheet-card m3-sheet-card--warn">
          <p className="text-xs font-medium text-m3-on-warn">下一步</p>
          <p className="mt-1 break-words text-sm text-m3-on-warn">
            {event.next_action}
          </p>
        </section>
      )}

      {currentStatus === 'waiting_user' && !allowStepApproval && step.tool === 'report_writer' && (
        <p className="rounded-xl bg-m3-warn-surface px-3.5 py-2.5 text-sm text-m3-on-warn">
          报告生成暂停了。请回到工作流页面，在上方“报告生成进度”卡片里找到恢复面板，按里面的说明选择继续；这里的“批准步骤”对报告无效。若没有看到恢复面板，请刷新页面。
        </p>
      )}

      {currentStatus === 'waiting_user' && allowStepApproval && onApprove && (
        <div className="flex gap-2 pt-2 border-t">
          <Button
            size="sm"
            onClick={() => onApprove(true)}
            disabled={approving}
          >
            批准步骤
          </Button>
          <Button
            size="sm"
            variant="destructive"
            onClick={() => onApprove(false)}
            disabled={approving}
          >
            拒绝
          </Button>
        </div>
      )}
    </div>
  )
}
