import { describe, expect, it, vi } from 'vitest'

import type { SceneQuality } from './performancePolicy'
import {
  createSceneModel,
  type SceneNodeKind,
} from './sceneModel'

const desktopQuality: SceneQuality = {
  dpr: 1.75,
  particles: 900,
  depthLayers: 4,
  postprocessing: true,
}

const expectedShapes: Record<SceneNodeKind, string> = {
  question: 'question-arc',
  fact: 'fact-disc',
  inference: 'inference-triangle',
  recommendation: 'recommendation-diamond',
  pending: 'pending-ring',
  approval: 'approval-gate',
  checkpoint: 'checkpoint-tetra',
  snapshot: 'snapshot-plane',
  decision: 'decision-poly',
}

describe('createSceneModel', () => {
  it('returns byte-for-byte equivalent data for the same seed', () => {
    const first = createSceneModel(1604, desktopQuality)
    const second = createSceneModel(1604, desktopQuality)

    expect(first.nodes).toEqual(second.nodes)
    expect(first.edges).toEqual(second.edges)
    expect(Array.from(first.particles)).toEqual(Array.from(second.particles))
  })

  it('does not depend on Math.random during model creation', () => {
    const random = vi.spyOn(Math, 'random').mockImplementation(() => {
      throw new Error('Math.random is forbidden in the scene model')
    })

    expect(() => createSceneModel(42, desktopQuality)).not.toThrow()
    expect(random).not.toHaveBeenCalled()
  })

  it('assigns a distinct shape identity to every semantic node kind', () => {
    const model = createSceneModel(7, desktopQuality)
    const shapesByKind = new Map<SceneNodeKind, Set<string>>()

    for (const node of model.nodes) {
      const shapes = shapesByKind.get(node.kind) ?? new Set<string>()
      shapes.add(node.shapeId)
      shapesByKind.set(node.kind, shapes)
    }

    for (const [kind, shapeId] of Object.entries(expectedShapes) as [
      SceneNodeKind,
      string,
    ][]) {
      expect(shapesByKind.get(kind)).toEqual(new Set([shapeId]))
    }
    expect(new Set(Object.values(expectedShapes)).size).toBe(9)
  })

  it('creates only edges whose endpoints exist', () => {
    const model = createSceneModel(99, desktopQuality)
    const nodeIds = new Set(model.nodes.map((node) => node.id))

    expect(model.edges.length).toBeGreaterThan(0)
    for (const edge of model.edges) {
      expect(nodeIds.has(edge.from), edge.from).toBe(true)
      expect(nodeIds.has(edge.to), edge.to).toBe(true)
      expect(edge.strength).toBeGreaterThan(0)
      expect(edge.strength).toBeLessThanOrEqual(1)
    }
  })

  it('respects the mobile node and particle budgets', () => {
    const mobileQuality: SceneQuality = {
      dpr: 1,
      particles: 180,
      depthLayers: 2,
      postprocessing: false,
    }
    const model = createSceneModel(1604, mobileQuality)

    expect(model.nodes.length).toBeLessThanOrEqual(24)
    expect(model.particles).toHaveLength(180 * 3)
  })

  it('keeps every generated coordinate finite', () => {
    const model = createSceneModel(1604, desktopQuality)

    for (const node of model.nodes) {
      expect(node.position.every(Number.isFinite)).toBe(true)
      expect(Number.isFinite(node.scale)).toBe(true)
    }
    expect(Array.from(model.particles).every(Number.isFinite)).toBe(true)
  })
})
