import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useWorkflowStore } from '@/stores/workflowStore'
import type { NodeEvent } from '@/types/events'

import { WorkflowNodeDetailPanel } from './WorkflowNodeDetailPanel'
import { resetElapsedClock } from './useElapsed'
import type { PlanStep } from '@/types/plan'

const step = {
  id: 's1', node_id: 'repo_ingest', title: '仓库调研', description: 'd', tool: 'repo_ingest',
  risk_level: 'low', requires_approval: false, depends_on: [], expected_outputs: [], status: 'proposed',
} as unknown as PlanStep

function event(node: string, status: NodeEvent['status'], seq: number, createdAt: string): NodeEvent {
  return { task_id: 't', seq, node, status, evidence_ids: [], created_at: createdAt }
}

describe('running node progress', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    resetElapsedClock()
  })
  afterEach(() => {
    resetElapsedClock()
    vi.useRealTimers()
  })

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

  it('keeps the clock through the pending gap after a page change', () => {
    const gap = { ...step, node_id: 'gap' }
    const view = render(<WorkflowNodeDetailPanel step={gap} status="running" />)
    act(() => { vi.advanceTimersByTime(70_000) })
    view.rerender(<WorkflowNodeDetailPanel step={gap} status="pending" />)
    expect(screen.queryByTestId('drawer-elapsed')).toBeNull()
    act(() => { vi.advanceTimersByTime(10_000) })
    view.rerender(<WorkflowNodeDetailPanel step={gap} status="running" />)
    expect(screen.getByTestId('drawer-elapsed')).toHaveTextContent('已运行 1分20秒')
  })

  it('anchors elapsed to the first running event and keeps it across a store reset', () => {
    const started = new Date(Date.now() - 125_000).toISOString()
    useWorkflowStore.getState().applyEvent(event('anchored', 'running', 1, started))
    useWorkflowStore.getState().applyEvent(event('anchored', 'running', 2, new Date().toISOString()))
    useWorkflowStore.getState().reset('t')
    render(<WorkflowNodeDetailPanel step={{ ...step, node_id: 'anchored' }} status="running" />)
    expect(screen.getByTestId('drawer-elapsed')).toHaveTextContent('已运行 2分05秒')
  })

  it('starts a new run at zero after the node finishes', () => {
    useWorkflowStore.getState().applyEvent(event('fresh', 'running', 1, new Date(Date.now() - 125_000).toISOString()))
    useWorkflowStore.getState().applyEvent(event('fresh', 'completed', 2, new Date().toISOString()))
    render(<WorkflowNodeDetailPanel step={{ ...step, node_id: 'fresh' }} status="running" />)
    expect(screen.getByTestId('drawer-elapsed')).toHaveTextContent('已运行 0分00秒')
  })
})
