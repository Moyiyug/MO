import { describe, expect, it } from 'vitest'

import type { NodeStatus } from '@/types/enums'

import { buildStepGraph, mergeGraphEdges } from './buildGraph'
import { NODE_HEX_TONE, NODE_TAB_LABEL, edgeThemeFor } from './flowTheme'

const statuses: NodeStatus[] = ['pending', 'running', 'waiting_user', 'completed', 'failed', 'skipped']

describe('flowTheme', () => {
  it('labels every status with a short Chinese tab word', () => {
    expect(NODE_TAB_LABEL).toEqual({
      pending: '待开始',
      running: '运行中',
      waiting_user: '待审批',
      completed: '已完成',
      failed: '失败',
      skipped: '已跳过',
    })
    for (const s of statuses) expect(NODE_HEX_TONE[s]).toBeTruthy()
  })

  it('animates only edges leading into a running node, dashes unfinished ones', () => {
    expect(edgeThemeFor('running').animated).toBe(true)
    expect(statuses.filter((s) => s !== 'running').every((s) => !edgeThemeFor(s).animated)).toBe(true)
    expect(edgeThemeFor('completed').strokeDasharray).toBeUndefined()
    expect(edgeThemeFor('pending').strokeDasharray).toBeDefined()
    expect(edgeThemeFor(undefined)).toEqual(edgeThemeFor('pending'))
  })

  it('keeps edges thin', () => {
    for (const s of statuses) expect(edgeThemeFor(s).strokeWidth).toBeLessThanOrEqual(2)
  })
})

describe('mergeGraphEdges with themed styles', () => {
  const step = (id: string, deps: string[]) =>
    ({ id, node_id: id, title: id, description: '', tool: 'repo_ingest', risk_level: 'low', requires_approval: false, expected_outputs: [], depends_on: deps, user_editable: true, status: 'approved' }) as never

  it('reuses unchanged edges but replaces them when the stroke style changes', () => {
    const steps = [step('a', []), step('b', ['a'])]
    const first = buildStepGraph(steps, { a: 'completed', b: 'pending' })
    const same = buildStepGraph(steps, { a: 'completed', b: 'pending' })
    expect(mergeGraphEdges(first.edges, same.edges)[0]).toBe(first.edges[0])
    const running = buildStepGraph(steps, { a: 'completed', b: 'running' })
    const merged = mergeGraphEdges(first.edges, running.edges)
    expect(merged[0]).toBe(running.edges[0])
    expect(merged[0].style?.stroke).toBe('#2F4FD0')
  })
})
