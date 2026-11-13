import { useCallback, useEffect, useMemo, useRef, type MouseEvent } from 'react'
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
import type { BackgroundVariant } from '@xyflow/react'
import '@xyflow/react/dist/style.css'

import type { NodeStatus } from '@/types/enums'
import type { PlanStep } from '@/types/plan'

import { useMotionSafe } from '@/components/common/visual/useMotionSafe'

import { buildStepGraph, mergeGraphEdges, mergeGraphNodes } from './buildGraph'
import { FlowEmptyState } from './FlowEmptyState'
import { StepNode } from './StepNode'

const nodeTypes = { stepNode: StepNode }

interface WorkflowFlowchartProps {
  steps: PlanStep[]
  nodeStatuses: Record<string, NodeStatus>
  unconfirmedNodeIds?: string[]
  onSelectStep: (step: PlanStep) => void
}

function FlowCanvas({ steps, nodeStatuses, unconfirmedNodeIds, onSelectStep }: WorkflowFlowchartProps) {
  const { prefersReducedMotion } = useMotionSafe()
  const graph = useMemo(() => {
    const model = buildStepGraph(steps, nodeStatuses)
    model.nodes.forEach((node) => { node.data.statusUnconfirmed = Boolean(unconfirmedNodeIds?.includes(node.id)) })
    if (prefersReducedMotion) model.edges.forEach((edge) => { edge.animated = false })
    return model
  }, [nodeStatuses, prefersReducedMotion, steps, unconfirmedNodeIds])
  const [nodes, setNodes, onNodesChange] = useNodesState(graph.nodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(graph.edges)
  const { fitView } = useReactFlow()
  const nodesInitialized = useNodesInitialized({ includeHiddenNodes: true })
  const autoFittedNodeCount = useRef<number | null>(null)

  useEffect(() => {
    setNodes((prev) => mergeGraphNodes(prev, graph.nodes))
    setEdges((prev) => mergeGraphEdges(prev, graph.edges))
  }, [graph, setEdges, setNodes])

  useEffect(() => {
    // fitView 只在挂载时生效一次；节点数量变化后等测量完成再适配一次，
    // 且每个节点数量只自动适配一次，避免覆盖用户的手动缩放与拖拽。
    if (!nodesInitialized || graph.nodes.length === 0) return
    if (autoFittedNodeCount.current === graph.nodes.length) return
    autoFittedNodeCount.current = graph.nodes.length
    void fitView({ padding: 0.24 })
  }, [fitView, graph.nodes.length, nodesInitialized])

  const onNodeClick = useCallback(
    (_event: MouseEvent, node: { id: string }) => {
      const step = steps.find((candidate) => candidate.node_id === node.id)
      if (step) onSelectStep(step)
    },
    [onSelectStep, steps],
  )

  if (steps.length === 0) return <FlowEmptyState />

  return (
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
      <Background variant={'dots' as BackgroundVariant} gap={24} size={1.2} color="rgba(70,72,83,0.22)" />
      <Controls />
    </ReactFlow>
  )
}

export default function WorkflowFlowchart(props: WorkflowFlowchartProps) {
  return (
    <ReactFlowProvider>
      <FlowCanvas {...props} />
    </ReactFlowProvider>
  )
}
