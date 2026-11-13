import { render, screen } from '@testing-library/react'
import { ReactFlowProvider, type Node, type NodeProps } from '@xyflow/react'
import { describe, expect, it } from 'vitest'

import type { NodeStatus } from '@/types/enums'
import type { PlanStep } from '@/types/plan'

import type { StepNodeData } from './buildGraph'
import { StepNode } from './StepNode'

const step = {
  id: 's1',
  node_id: 'repo_ingest',
  title: '仓库调研',
  description: '',
  tool: 'repo_ingest',
  risk_level: 'low',
  requires_approval: false,
  expected_outputs: [],
  depends_on: [],
  user_editable: true,
  status: 'approved',
} as PlanStep

function renderNode(displayStatus: NodeStatus, overrides: Partial<PlanStep> = {}, statusUnconfirmed = false) {
  const props = {
    id: 'repo_ingest',
    data: { step: { ...step, ...overrides }, displayStatus, label: step.title, statusUnconfirmed },
  } as unknown as NodeProps<Node<StepNodeData>>
  return render(
    <ReactFlowProvider>
      <StepNode {...props} />
    </ReactFlowProvider>,
  )
}

describe('StepNode (P7 operation card)', () => {
  it('labels a terminal step without a final event as unconfirmed rather than not started', () => {
    renderNode('pending', {}, true)
    expect(screen.getByText('状态未确认')).toBeVisible()
    expect(screen.queryByText('待开始')).not.toBeInTheDocument()
    expect(screen.queryByTestId('node-elapsed')).not.toBeInTheDocument()
  })
  it.each([
    ['pending', '待开始'],
    ['running', '运行中'],
    ['waiting_user', '待审批'],
    ['completed', '已完成'],
    ['failed', '失败'],
    ['skipped', '已跳过'],
  ] as const)('shows %s as the black tab word %s and exposes data-status', (status, label) => {
    renderNode(status)
    expect(screen.getByText(label)).toBeInTheDocument()
    expect(screen.getByTestId('flow-node')).toHaveAttribute('data-status', status)
    expect(screen.getByText('仓库调研')).toBeInTheDocument()
  })

  it('marks high-risk or approval-gated steps in the tab', () => {
    renderNode('pending', { requires_approval: true })
    expect(screen.getByLabelText('高风险步骤')).toBeInTheDocument()
  })

  it('does not mark ordinary steps as high risk', () => {
    renderNode('pending')
    expect(screen.queryByLabelText('高风险步骤')).toBeNull()
  })

  it('shows elapsed time only while running', () => {
    renderNode('running')
    expect(screen.getByTestId('node-elapsed')).toBeInTheDocument()
  })
})
