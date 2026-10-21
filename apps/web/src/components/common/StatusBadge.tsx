import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  XCircle,
} from 'lucide-react'
import type { ReactNode } from 'react'

import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import { TASK_STATUS_COPY, NODE_STATUS_COPY } from '@/lib/uiCopy'
import {
  NODE_STYLE,
} from '@/features/workflow/statusColor'
import type { NodeStatus, TaskStatus } from '@/types/enums'

// ─── 图标映射 ────────────────────────────────────────────────────────

const NODE_STATUS_ICON: Partial<Record<NodeStatus, ReactNode>> = {
  running: <Loader2 className="h-3 w-3 animate-spin" aria-hidden />,
  waiting_user: <AlertCircle className="h-3 w-3" aria-hidden />,
  completed: <CheckCircle2 className="h-3 w-3" aria-hidden />,
  failed: <XCircle className="h-3 w-3" aria-hidden />,
}

// ─── TaskStatusBadge ───────────────────────────────────────────────

interface TaskStatusBadgeProps {
  status: TaskStatus
  className?: string
  /** 是否显示图标，默认 true */
  showIcon?: boolean
}

const TASK_STATUS_TONE: Partial<Record<TaskStatus, 'is-running' | 'is-waiting' | 'is-draft' | 'is-done' | 'is-failed'>> = {
  REPORT_DRAFT: 'is-draft',
  PLANNING: 'is-running',
  EXECUTING: 'is-running',
  REPLANNING: 'is-running',
  WAITING_USER_CLARIFICATION: 'is-waiting',
  WAITING_USER_APPROVAL: 'is-waiting',
  REVIEW_REQUIRED: 'is-waiting',
  PLAN_APPROVED: 'is-done',
  DONE: 'is-done',
  FAILED: 'is-failed',
}

/** AUDIT §2.x status pills: grey by default, colour only for running / waiting / done / failed. */
export function TaskStatusBadge({
  status,
  className,
  showIcon = true,
}: TaskStatusBadgeProps) {
  const copy = TASK_STATUS_COPY[status]
  const label = copy?.label ?? status
  return (
    <span className={cn('ui-status', TASK_STATUS_TONE[status], className)} aria-label={`任务状态：${label}`}>
      {showIcon ? <span className="ui-dot" aria-hidden /> : null}
      {label}
    </span>
  )
}

// ─── NodeStatusBadge ────────────────────────────────────────────────

interface NodeStatusBadgeProps {
  status: NodeStatus
  className?: string
  /** 是否显示图标，默认 true */
  showIcon?: boolean
}

export function NodeStatusBadge({
  status,
  className,
  showIcon = true,
}: NodeStatusBadgeProps) {
  const copy = NODE_STATUS_COPY[status]
  const label = copy?.label ?? status
  const style = NODE_STYLE[status]
  const icon = showIcon ? NODE_STATUS_ICON[status] : null

  return (
    <Badge
      variant="outline"
      className={cn(
        'inline-flex items-center gap-1 border font-normal shadow-[0_1px_0_rgba(255,255,255,0.72)_inset]',
        style,
        className,
      )}
      aria-label={`节点状态：${label}`}
    >
      {icon}
      {label}
    </Badge>
  )
}
