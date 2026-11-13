import { render, waitFor } from '@testing-library/react'
import { createElement, type ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { PlanStep } from '@/types/plan'

import WorkflowFlowchart from './WorkflowFlowchart'

const fitView = vi.fn()

vi.mock('@xyflow/react', () => ({
  ReactFlowProvider: ({ children }: { children: ReactNode }) => children,
  ReactFlow: ({ nodes }: { nodes: Array<{ id: string; data: { statusUnconfirmed?: boolean } }> }) =>
    createElement('div', { 'data-testid': 'workflow-graph' }, nodes.map((node) => `${node.id}:${Boolean(node.data.statusUnconfirmed)}`).join(',')),
  Background: () => null,
  Controls: () => null,
  useNodesState: (initial: unknown[]) => [initial, vi.fn(), vi.fn()],
  useEdgesState: (initial: unknown[]) => [initial, vi.fn(), vi.fn()],
  useNodesInitialized: () => true,
  useReactFlow: () => ({ fitView }),
}))

const steps: PlanStep[] = [
  {
    id: 'step-1',
    node_id: 'repo_ingest',
    title: '读取仓库资料',
    description: 'Read repository evidence',
    tool: 'repo_ingest',
    risk_level: 'high',
    requires_approval: true,
    expected_outputs: [],
    depends_on: [],
    user_editable: true,
    status: 'approved',
  },
]

describe('WorkflowFlowchart', () => {
  beforeEach(() => {
    fitView.mockReset()
  })

  it('refits the workflow canvas once after the nodes are measured', async () => {
    const view = render(<WorkflowFlowchart steps={steps} nodeStatuses={{}} onSelectStep={vi.fn()} />)

    await waitFor(() => expect(fitView).toHaveBeenCalledWith({ padding: 0.24 }))
    expect(fitView).toHaveBeenCalledTimes(1)

    view.rerender(
      <WorkflowFlowchart steps={steps} nodeStatuses={{ repo_ingest: 'running' }} onSelectStep={vi.fn()} />,
    )

    expect(fitView).toHaveBeenCalledTimes(1)
  })

  it('shows the crosshair empty state when there are no steps', () => {
    const view = render(<WorkflowFlowchart steps={[]} nodeStatuses={{}} onSelectStep={vi.fn()} />)
    expect(view.getByTestId('flow-empty')).toBeInTheDocument()
    expect(view.queryByTestId('workflow-graph')).toBeNull()
  })

  it('passes unconfirmed terminal state to the graph nodes without inventing completion', () => {
    const view = render(<WorkflowFlowchart steps={steps} nodeStatuses={{ repo_ingest: 'pending' }} unconfirmedNodeIds={['repo_ingest']} onSelectStep={vi.fn()} />)
    expect(view.getByTestId('workflow-graph')).toHaveTextContent('repo_ingest:true')
  })
})
