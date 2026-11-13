import { describe, expect, it } from 'vitest'

import type { PlanStep } from '@/types/plan'

import { buildStepGraph, mergeGraphEdges, mergeGraphNodes } from './buildGraph'

function step(id: string, nodeId: string, dependsOn: string[] = []): PlanStep {
  return {
    id,
    node_id: nodeId,
    title: id,
    description: '',
    tool: 'repo_ingest',
    risk_level: 'low',
    requires_approval: false,
    expected_outputs: [],
    depends_on: dependsOn,
    user_editable: true,
    status: 'pending',
  }
}

const steps = [step('s1', 'n1'), step('s2', 'n2', ['s1'])]

describe('mergeGraphNodes', () => {
  const prev = buildStepGraph(steps).nodes
  prev[0] = { ...prev[0], measured: { width: 200, height: 90 }, position: { x: 5, y: 7 } }
  const next = buildStepGraph(steps, { [prev[0].id]: 'running' }).nodes

  it('keeps measured size and dragged position when status changes', () => {
    const merged = mergeGraphNodes(prev, next)
    expect(merged[0].data.displayStatus).toBe('running')
    expect(merged[0].measured).toEqual({ width: 200, height: 90 })
    expect(merged[0].position).toEqual({ x: 5, y: 7 })
  })

  it('returns the same object for a node whose data did not change', () => {
    const merged = mergeGraphNodes(prev, next)
    expect(merged[1]).toBe(prev[1])
  })

  it('updates an already visible pending node when its terminal status becomes unconfirmed', () => {
    const terminal = buildStepGraph(steps).nodes
    terminal[0].data.statusUnconfirmed = true
    const merged = mergeGraphNodes(prev, terminal)
    expect(merged[0].data.statusUnconfirmed).toBe(true)
    expect(merged[0].data.displayStatus).toBe('pending')
    expect(merged[0].position).toEqual({ x: 5, y: 7 })
  })

  it('appends a node that was not in the previous graph', () => {
    const extra = buildStepGraph([...steps, step('s3', 'n3')]).nodes
    const merged = mergeGraphNodes(prev, extra)
    const added = extra.find((node) => node.id === 'n3')
    expect(merged.find((node) => node.id === 'n3')).toBe(added)
  })
})

describe('mergeGraphEdges', () => {
  it('returns the previous edge when animation did not change', () => {
    const prev = buildStepGraph(steps).edges
    const next = buildStepGraph(steps).edges
    expect(mergeGraphEdges(prev, next)[0]).toBe(prev[0])
  })
})
