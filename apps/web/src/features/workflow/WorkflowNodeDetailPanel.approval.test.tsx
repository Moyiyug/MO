import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { NodeEvent } from '@/types/events'
import type { PlanStep } from '@/types/plan'

import { WorkflowNodeDetailPanel } from './WorkflowNodeDetailPanel'

const step: PlanStep = {
  id: 's',
  node_id: 'repo_ingest',
  title: 'Ingest',
  description: 'd',
  tool: 'repo_ingest',
  risk_level: 'low',
  requires_approval: false,
  expected_outputs: [],
  depends_on: [],
  user_editable: false,
  status: 'pending',
}
const waiting: NodeEvent = {
  task_id: 't',
  seq: 1,
  node: 'repo_ingest',
  status: 'waiting_user',
  created_at: '2026-06-01T12:00:00Z',
}

describe('drawer approval row', () => {
  it('does not say 否 while the node is waiting for approval', () => {
    render(<WorkflowNodeDetailPanel step={step} event={waiting} status="waiting_user" allowStepApproval />)
    expect(screen.getByText('是（本次运行中触发）')).toBeInTheDocument()
  })
  it('points a stuck report to the recovery panel', () => {
    const rw = { ...step, node_id: 'report_writer', tool: 'report_writer' as const }
    render(<WorkflowNodeDetailPanel step={rw} event={{ ...waiting, node: "report_writer" }} status="waiting_user" />)
    expect(screen.getByText(/报告生成进度.*恢复面板/)).toBeInTheDocument()
  })
})
