import { memo } from 'react'
import {
  Handle,
  Position,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import { AlertTriangle, CheckCircle2, XCircle } from 'lucide-react'

import { NodeStatusBadge } from '@/components/common/StatusBadge'
import { OrnamentLayer } from '@/components/common/visual/OrnamentLayer'
import { NODE_STYLE } from '@/features/workflow/statusColor'
import { cn } from '@/lib/utils'
import { STEP_TOOL_COPY } from '@/lib/uiCopy'

import type { StepNodeData } from './buildGraph'
import { formatElapsed, useElapsed } from './useElapsed'

function StepNodeComponent({ data }: NodeProps<Node<StepNodeData>>) {
  const { step, displayStatus } = data
  const elapsed = useElapsed(displayStatus === 'running', step.id)
  const isHighRisk =
    step.risk_level === 'high' || step.requires_approval
  const statusMark =
    displayStatus === 'completed' ? (
      <CheckCircle2 className="h-4 w-4 text-emerald-600" aria-label="已完成" />
    ) : displayStatus === 'failed' ? (
      <XCircle className="h-4 w-4 text-red-600" aria-label="失败" />
    ) : isHighRisk ? (
      <AlertTriangle
        className="h-4 w-4 shrink-0 text-amber-600"
        aria-label="高风险步骤"
      />
    ) : null

  const ornament =
    displayStatus === 'running' ? (
      <OrnamentLayer
        variant="research-flow"
        motion="draw"
        density="low"
        tone="blue"
        size="sm"
      />
    ) : displayStatus === 'waiting_user' ? (
      <OrnamentLayer
        variant="halo"
        motion="pulse"
        density="low"
        tone="amber"
        size="sm"
      />
    ) : displayStatus === 'completed' ? (
      <OrnamentLayer
        variant="completion-bloom"
        motion="settle"
        density="medium"
        tone="green"
        size="sm"
      />
    ) : null

  return (
    <div
      className={cn(
        'mo-ornament-host mo-blueprint-panel min-w-[200px] max-w-[240px] rounded-lg border-2 px-3 py-2 shadow-sm transition-transform duration-200',
        displayStatus === 'running' && 'scale-[1.02] shadow-blue-200/60',
        displayStatus === 'completed' && 'bg-emerald-50/35',
        NODE_STYLE[displayStatus],
      )}
    >
      {ornament}
      <Handle type="target" position={Position.Left} className="!bg-slate-400" />
      <div className="mo-ornament-content flex flex-col gap-1.5">
        <div className="flex items-start justify-between gap-2">
          <span className="line-clamp-2 min-w-0 break-words text-sm font-medium leading-tight">
            {step.title}
          </span>
          {statusMark}
        </div>
        <NodeStatusBadge status={displayStatus} />
        <span className="text-xs text-muted-foreground" title={step.tool}>
          {STEP_TOOL_COPY[step.tool]?.label ?? step.tool}
        </span>
        {elapsed !== null && (
          <span className="text-xs text-blue-700" data-testid="node-elapsed">已运行 {formatElapsed(elapsed)}</span>
        )}
      </div>
      <Handle type="source" position={Position.Right} className="!bg-slate-400" />
    </div>
  )
}

export const StepNode = memo(StepNodeComponent)
