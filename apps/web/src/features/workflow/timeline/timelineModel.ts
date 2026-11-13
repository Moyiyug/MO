import { STEP_TOOL_COPY } from '@/lib/uiCopy'
import type { NodeStatus } from '@/types/enums'
import type { NodeEvent } from '@/types/events'
import type { PlanStep } from '@/types/plan'

import { orderedStepsByDependency, stepStatusToDisplayStatus } from '../buildGraph'

export interface TimelineItem {
  nodeId: string
  stepId: string
  index: number
  title: string
  toolLabel: string
  status: NodeStatus
  statusUnconfirmed?: boolean
  summary: string | null
  logs: string[]
  errorMessage: string | null
  nextAction: string | null
  highRisk: boolean
}

const JSONISH = /^\s*[[{]/
const DEBUG_LINE = /^\s*(DEBUG|TRACE)\b/i
const KEY_VALUES = /\b[a-z_]+=\S+(\s+[a-z_]+=\S+){2,}/

export function friendlyLogs(logs: string[] | undefined, limit = 5): string[] {
  const kept = (logs ?? []).filter((line) => !JSONISH.test(line) && !DEBUG_LINE.test(line) && !KEY_VALUES.test(line))
  return kept.slice(-limit).map((line) => (line.length > 160 ? `${line.slice(0, 160)}…` : line))
}

function nonempty(value: string | null | undefined): string | null {
  const text = value?.trim()
  return text ? text : null
}

export function buildTimelineItems(
  steps: PlanStep[],
  statuses: Record<string, NodeStatus>,
  events: Record<string, NodeEvent>,
  executionFinished: boolean,
): TimelineItem[] {
  return orderedStepsByDependency(steps).map((step, index) => {
    const event = events[step.node_id]
    let status: NodeStatus = statuses[step.node_id] ?? stepStatusToDisplayStatus(step)
    let statusUnconfirmed = false
    if (executionFinished && ['pending', 'running', 'waiting_user'].includes(status)) {
      status = stepStatusToDisplayStatus(step)
      statusUnconfirmed = status === 'pending'
    }
    return {
      nodeId: step.node_id,
      stepId: step.id,
      index: index + 1,
      title: step.title,
      toolLabel: STEP_TOOL_COPY[step.tool]?.label ?? step.tool,
      status,
      statusUnconfirmed,
      summary: nonempty(event?.output_summary) ?? nonempty(event?.input_summary),
      logs: friendlyLogs(event?.logs),
      errorMessage: event?.error_message ?? null,
      nextAction: executionFinished ? null : event?.next_action ?? null,
      highRisk: step.risk_level === 'high' || step.requires_approval,
    }
  })
}

export function currentTimelineNodeId(items: TimelineItem[]): string | null {
  const waiting = items.find((item) => item.status === 'waiting_user')
  if (waiting) return waiting.nodeId
  const running = items.find((item) => item.status === 'running')
  if (running) return running.nodeId
  const failed = items.filter((item) => item.status === 'failed')
  return failed.at(-1)?.nodeId ?? null
}
