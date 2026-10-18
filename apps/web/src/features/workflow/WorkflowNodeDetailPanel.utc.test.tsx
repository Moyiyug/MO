import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { NodeEvent } from '@/types/events'
import type { PlanStep } from '@/types/plan'

import { WorkflowNodeDetailPanel } from './WorkflowNodeDetailPanel'

const stamp = '2026-06-01T12:00:00Z'

const step: PlanStep = {
  id: 'step-1',
  node_id: 'report_writer',
  title: 'Write the report',
  description: 'Draft the reader report.',
  tool: 'report_writer',
  risk_level: 'low',
  requires_approval: false,
  expected_outputs: [],
  depends_on: [],
  user_editable: false,
  status: 'pending',
}

const event: NodeEvent = {
  task_id: 'task-1',
  seq: 1,
  node: 'report_writer',
  status: 'completed',
  created_at: stamp,
}

describe('WorkflowNodeDetailPanel UTC timestamps', () => {
  it('renders a Z timestamp with the same toLocaleString result', () => {
    const expected = new Date(stamp).toLocaleString('zh-CN', { hour12: false })
    render(<WorkflowNodeDetailPanel step={step} event={event} />)
    expect(new Date(stamp).getTime()).toBe(Date.UTC(2026, 5, 1, 12, 0, 0))
    expect(screen.getByText(`最近更新：${expected}`)).toBeInTheDocument()
  })
})
