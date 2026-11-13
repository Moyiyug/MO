import type { Edge, MarkerType, Node } from '@xyflow/react'

import type { PlanStep } from '@/types/plan'
import type { NodeStatus } from '@/types/enums'

import { edgeThemeFor } from './flowTheme'

export type StepNodeData = {
  step: PlanStep
  /** M3 静态计划态 — 不伪造 running/completed */
  displayStatus: NodeStatus
  statusUnconfirmed?: boolean
  label: string
} & Record<string, unknown>

const COLUMN_GAP = 290
const ROW_GAP = 170
const STAGGER_Y = 30

export function stepStatusToDisplayStatus(step: PlanStep): NodeStatus {
  if (step.status === 'skipped') return 'skipped'
  return 'pending'
}

/**
 * Natural reading flow layout.
 * Nodes flow left → right in rows, top → bottom.
 * Gentle vertical stagger per column to break monotony.
 * No direction reversal — always reads like a page.
 */
function getJourneyPosition(index: number, total: number) {
  const perRow = total <= 6 ? 3 : 4
  const row = Math.floor(index / perRow)
  const col = index % perRow
  // Gentle indent on alternate rows (like a paragraph), no reversal
  const rowIndent = row % 2 === 1 ? 40 : 0
  return {
    x: col * COLUMN_GAP + rowIndent,
    y: row * ROW_GAP + (col % 2 === 1 ? STAGGER_Y : -STAGGER_Y * 0.4),
  }
}

/**
 * Topological sort (Kahn's algorithm) respecting depends_on.
 * Nodes with no dependencies retain original array order.
 * For cycles or missing deps, remaining nodes are appended in original order.
 */
export function orderedStepsByDependency(steps: PlanStep[]): PlanStep[] {
  const byId = new Map(steps.map((s) => [s.id, s]))
  const inDegree = new Map<string, number>()
  const adj = new Map<string, string[]>()

  for (const s of steps) {
    inDegree.set(s.id, 0)
    adj.set(s.id, [])
  }

  for (const s of steps) {
    for (const dep of s.depends_on) {
      if (byId.has(dep)) {
        adj.get(dep)!.push(s.id)
        inDegree.set(s.id, (inDegree.get(s.id) ?? 0) + 1)
      }
    }
  }

  const result: PlanStep[] = []
  const queue = steps.filter((s) => (inDegree.get(s.id) ?? 0) === 0)

  while (queue.length > 0) {
    const current = queue.shift()!
    result.push(current)
    for (const neighbor of adj.get(current.id) ?? []) {
      const newDegree = (inDegree.get(neighbor) ?? 1) - 1
      inDegree.set(neighbor, newDegree)
      if (newDegree === 0) {
        queue.push(byId.get(neighbor)!)
      }
    }
  }

  // Append any steps not yet included (cycles or missing deps) in original order
  if (result.length < steps.length) {
    const included = new Set(result.map((s) => s.id))
    for (const s of steps) {
      if (!included.has(s.id)) result.push(s)
    }
  }

  return result
}

/** Journey layout with topological sort; statusMap from SSE events */
export function buildStepGraph(
  steps: PlanStep[],
  statusMap: Record<string, NodeStatus> = {},
): {
  nodes: Node<StepNodeData>[]
  edges: Edge[]
} {
  if (steps.length === 0) {
    return { nodes: [], edges: [] }
  }

  const byId = new Map(steps.map((s) => [s.id, s]))
  // F-002: node_id 映射 — PlanStep.id → WorkflowNode
  const nodeIdByStepId = new Map(steps.map((s) => [s.id, s.node_id]))

  // Journey layout
  const ordered = orderedStepsByDependency(steps)

  const nodes: Node<StepNodeData>[] = []
  ordered.forEach((step, index) => {
    nodes.push({
      id: step.node_id,
      type: 'stepNode',
      position: getJourneyPosition(index, ordered.length),
      data: {
        step,
        displayStatus:
          statusMap[step.node_id] ?? stepStatusToDisplayStatus(step),
        label: step.title,
      },
    })
  })

  const edges: Edge[] = []
  for (const step of steps) {
    for (const dep of step.depends_on) {
      if (byId.has(dep)) {
        const targetStatus = statusMap[step.node_id]
        const sourceNodeId = nodeIdByStepId.get(dep) ?? dep
        const theme = edgeThemeFor(targetStatus)
        edges.push({
          id: `${dep}->${step.id}`,
          source: sourceNodeId,
          target: step.node_id,
          animated: theme.animated,
          type: 'smoothstep',
          markerEnd: { type: 'arrowclosed' as MarkerType, width: 12, height: 12, color: theme.stroke },
          style: {
            stroke: theme.stroke,
            strokeWidth: theme.strokeWidth,
            strokeDasharray: theme.strokeDasharray,
          },
        })
      }
    }
  }

  return { nodes, edges }
}

/** 只更新 data（和结构变化的节点）；保留 prev 里已有的 measured/width/height/position/selected。 */
export function mergeGraphNodes(prev: Node<StepNodeData>[], next: Node<StepNodeData>[]): Node<StepNodeData>[] {
  const prevById = new Map(prev.map((node) => [node.id, node]))
  return next.map((node) => {
    const old = prevById.get(node.id)
    if (!old) return node
    const sameData =
      old.data.displayStatus === node.data.displayStatus &&
      old.data.statusUnconfirmed === node.data.statusUnconfirmed &&
      old.data.label === node.data.label &&
      old.data.step === node.data.step
    return sameData ? old : { ...old, data: node.data }
  })
}

export function mergeGraphEdges(prev: Edge[], next: Edge[]): Edge[] {
  const prevById = new Map(prev.map((edge) => [edge.id, edge]))
  return next.map((edge) => {
    const old = prevById.get(edge.id)
    return old &&
      old.animated === edge.animated &&
      old.style?.strokeWidth === edge.style?.strokeWidth &&
      old.style?.stroke === edge.style?.stroke &&
      old.style?.strokeDasharray === edge.style?.strokeDasharray
      ? old
      : edge
  })
}
