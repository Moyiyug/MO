import { memo } from 'react'
import {
  Handle,
  Position,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import { AlertTriangle, Check, Loader2, Minus, Pause, X } from 'lucide-react'

import { HexIcon } from '@/components/common/visual/blueprint/HexIcon'
import { useMotionSafe } from '@/components/common/visual/useMotionSafe'
import { cn } from '@/lib/utils'
import { STEP_TOOL_COPY } from '@/lib/uiCopy'

import type { StepNodeData } from './buildGraph'
import { NODE_HEX_TONE, NODE_TAB_LABEL } from './flowTheme'
import { elapsedPhase, formatElapsed, useElapsed } from './useElapsed'

const HEX_ICON: Record<string, typeof Check | null> = {
  completed: Check,
  running: Loader2,
  waiting_user: Pause,
  failed: X,
  skipped: Minus,
}

function StepNodeComponent({ data }: NodeProps<Node<StepNodeData>>) {
  const { step, displayStatus } = data
  const elapsed = useElapsed(elapsedPhase(displayStatus), step.node_id)
  const { prefersReducedMotion } = useMotionSafe()
  const isHighRisk =
    step.risk_level === 'high' || step.requires_approval
  const Icon = HEX_ICON[displayStatus] ?? null

  return (
    <div
      className={cn('mo-op-node', prefersReducedMotion ? null : 'mo-op-reveal')}
      data-status={displayStatus}
      data-testid="flow-node"
    >
      <Handle type="target" position={Position.Left} className="mo-op-handle" />
      <div className="mo-op-tab">
        <span>{data.statusUnconfirmed ? '状态未确认' : NODE_TAB_LABEL[displayStatus]}</span>
        {isHighRisk ? (
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-label="高风险步骤" />
        ) : null}
      </div>
      <div className="mo-op-body">
        <HexIcon tone={NODE_HEX_TONE[displayStatus]} size={30}>
          {Icon ? (
            <Icon
              className={cn('h-3.5 w-3.5', displayStatus === 'running' && !prefersReducedMotion && 'animate-spin')}
              strokeWidth={3}
            />
          ) : null}
        </HexIcon>
        <div className="mo-op-text">
          <span className="mo-op-title" title={step.title}>
            {step.title}
          </span>
          <div className="mo-op-sub" title={step.tool}>
            {STEP_TOOL_COPY[step.tool]?.label ?? step.tool}
          </div>
          {elapsed !== null && (
            <div className="mo-op-sub mo-op-elapsed" data-testid="node-elapsed">已运行 {formatElapsed(elapsed)}</div>
          )}
        </div>
      </div>
      <Handle type="source" position={Position.Right} className="mo-op-handle" />
    </div>
  )
}

export const StepNode = memo(StepNodeComponent)
