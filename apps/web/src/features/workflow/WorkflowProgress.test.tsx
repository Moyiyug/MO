import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { WorkflowNodeDetailPanel } from './WorkflowNodeDetailPanel'
import type { PlanStep } from '@/types/plan'

const step = {
  id: 's1', node_id: 'repo_ingest', title: '仓库调研', description: 'd', tool: 'repo_ingest',
  risk_level: 'low', requires_approval: false, depends_on: [], expected_outputs: [], status: 'proposed',
} as unknown as PlanStep

describe('running node progress', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('shows ticking elapsed time and the big-repo note while running', () => {
    render(<WorkflowNodeDetailPanel step={step} status="running" event={{ task_id: 't', seq: 1, node: 'repo_ingest', status: 'running', evidence_ids: [], logs: ['仓库调研进行中：第 1/2 个仓库 x'], created_at: new Date().toISOString() } as never} />)
    expect(screen.getByTestId('drawer-elapsed')).toHaveTextContent('已运行 0分00秒')
    expect(screen.getByTestId('drawer-elapsed')).toHaveTextContent('大仓库')
    act(() => { vi.advanceTimersByTime(65_000) })
    expect(screen.getByTestId('drawer-elapsed')).toHaveTextContent('已运行 1分05秒')
  })

  it('shows nothing when not running', () => {
    render(<WorkflowNodeDetailPanel step={step} status="completed" />)
    expect(screen.queryByTestId('drawer-elapsed')).toBeNull()
  })

  it('keeps the timer when the drawer is reopened (same node, remount)', () => {
    const first = render(<WorkflowNodeDetailPanel step={{ ...step, id: 'keep' }} status="running" />)
    act(() => { vi.advanceTimersByTime(70_000) })
    first.unmount()
    render(<WorkflowNodeDetailPanel step={{ ...step, id: 'keep' }} status="running" />)
    expect(screen.getByTestId('drawer-elapsed')).toHaveTextContent('已运行 1分10秒')
  })
})
