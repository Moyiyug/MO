import type { SceneQuality } from './performancePolicy'

export type SceneNodeKind =
  | 'question'
  | 'fact'
  | 'inference'
  | 'recommendation'
  | 'pending'
  | 'approval'
  | 'checkpoint'
  | 'snapshot'
  | 'decision'

export type SceneShapeId =
  | 'question-arc'
  | 'fact-disc'
  | 'inference-triangle'
  | 'recommendation-diamond'
  | 'pending-ring'
  | 'approval-gate'
  | 'checkpoint-tetra'
  | 'snapshot-plane'
  | 'decision-poly'

export type SceneChapter = 0 | 1 | 2 | 3

export interface SceneNode {
  id: string
  kind: SceneNodeKind
  shapeId: SceneShapeId
  chapter: SceneChapter
  position: readonly [number, number, number]
  scale: number
}

export interface SceneEdge {
  from: string
  to: string
  strength: number
  chapter: SceneChapter
}

export interface WelcomeSceneModel {
  nodes: SceneNode[]
  edges: SceneEdge[]
  particles: Float32Array
}

interface CoreNodeSpec {
  id: string
  kind: SceneNodeKind
  chapter: SceneChapter
  position: readonly [number, number, number]
}

export const shapeIdByKind: Record<SceneNodeKind, SceneShapeId> = {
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

const coreNodeSpecs: readonly CoreNodeSpec[] = [
  { id: 'question-1', kind: 'question', chapter: 0, position: [-5.2, -1.2, 0] },
  { id: 'question-2', kind: 'question', chapter: 0, position: [-4.7, 0.2, -0.2] },
  { id: 'question-3', kind: 'question', chapter: 0, position: [-4, 1.35, -0.5] },
  { id: 'pending-problem', kind: 'pending', chapter: 0, position: [-3.4, 0.25, -0.8] },
  { id: 'fact-1', kind: 'fact', chapter: 1, position: [-2.5, -1.55, -0.2] },
  { id: 'fact-2', kind: 'fact', chapter: 1, position: [-2.45, 0, -0.4] },
  { id: 'fact-3', kind: 'fact', chapter: 1, position: [-2.15, 1.5, -0.7] },
  { id: 'inference-1', kind: 'inference', chapter: 1, position: [-1.2, 0.55, -0.5] },
  { id: 'inference-2', kind: 'inference', chapter: 1, position: [-0.9, -1, -0.7] },
  { id: 'pending-evidence', kind: 'pending', chapter: 1, position: [-0.1, 1.25, -1] },
  { id: 'checkpoint-before', kind: 'checkpoint', chapter: 2, position: [0.45, -1.5, -0.3] },
  { id: 'approval-gate', kind: 'approval', chapter: 2, position: [1.55, -0.55, -0.55] },
  { id: 'decision-resume', kind: 'decision', chapter: 2, position: [2.45, 0.35, -0.8] },
  { id: 'checkpoint-after', kind: 'checkpoint', chapter: 2, position: [3.15, 1.25, -1] },
  { id: 'snapshot-1', kind: 'snapshot', chapter: 3, position: [3.35, -1.5, -0.3] },
  { id: 'snapshot-2', kind: 'snapshot', chapter: 3, position: [4.05, -0.7, -0.55] },
  { id: 'snapshot-3', kind: 'snapshot', chapter: 3, position: [4.75, 0.1, -0.8] },
  { id: 'recommendation', kind: 'recommendation', chapter: 3, position: [5.45, 1, -1.1] },
  { id: 'pending-version', kind: 'pending', chapter: 3, position: [4.95, 1.8, -1.35] },
]

const coreEdges: readonly SceneEdge[] = [
  { from: 'question-1', to: 'question-2', strength: 0.45, chapter: 0 },
  { from: 'question-2', to: 'question-3', strength: 0.52, chapter: 0 },
  { from: 'question-3', to: 'pending-problem', strength: 0.38, chapter: 0 },
  { from: 'fact-1', to: 'inference-1', strength: 0.88, chapter: 1 },
  { from: 'fact-2', to: 'inference-1', strength: 0.72, chapter: 1 },
  { from: 'fact-3', to: 'inference-2', strength: 0.67, chapter: 1 },
  { from: 'inference-1', to: 'pending-evidence', strength: 0.44, chapter: 1 },
  { from: 'inference-2', to: 'pending-evidence', strength: 0.34, chapter: 1 },
  { from: 'checkpoint-before', to: 'approval-gate', strength: 0.9, chapter: 2 },
  { from: 'approval-gate', to: 'decision-resume', strength: 1, chapter: 2 },
  { from: 'decision-resume', to: 'checkpoint-after', strength: 0.92, chapter: 2 },
  { from: 'snapshot-1', to: 'snapshot-2', strength: 0.72, chapter: 3 },
  { from: 'snapshot-2', to: 'snapshot-3', strength: 0.82, chapter: 3 },
  { from: 'snapshot-3', to: 'recommendation', strength: 0.9, chapter: 3 },
  { from: 'snapshot-3', to: 'pending-version', strength: 0.4, chapter: 3 },
]

const ambientKinds: readonly SceneNodeKind[] = [
  'question',
  'fact',
  'inference',
  'checkpoint',
  'snapshot',
  'pending',
]

const chapterAnchors = [
  'question-2',
  'inference-1',
  'decision-resume',
  'snapshot-2',
] as const

function createRandom(seed: number) {
  let state = (Number.isFinite(seed) ? seed : 0) >>> 0

  return () => {
    state = (state + 0x6d2b79f5) >>> 0
    let value = state
    value = Math.imul(value ^ (value >>> 15), value | 1)
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61)
    return ((value ^ (value >>> 14)) >>> 0) / 4_294_967_296
  }
}

function between(random: () => number, min: number, max: number) {
  return min + (max - min) * random()
}

function particleCountFor(quality: SceneQuality) {
  const requested = Number.isFinite(quality.particles)
    ? Math.floor(quality.particles)
    : 0
  return Math.max(0, Math.min(900, requested))
}

function nodeBudgetFor(particleCount: number) {
  if (particleCount === 0) return coreNodeSpecs.length
  if (particleCount <= 180) return 24
  if (particleCount <= 360) return 36
  return 60
}

export function createSceneModel(
  seed: number,
  quality: SceneQuality,
): WelcomeSceneModel {
  const random = createRandom(seed)
  const nodes: SceneNode[] = coreNodeSpecs.map((spec) => ({
    ...spec,
    shapeId: shapeIdByKind[spec.kind],
    position: [
      spec.position[0] + between(random, -0.12, 0.12),
      spec.position[1] + between(random, -0.12, 0.12),
      spec.position[2] + between(random, -0.08, 0.08),
    ],
    scale: between(random, 0.78, 1.18),
  }))
  const edges: SceneEdge[] = [...coreEdges]
  const particleCount = particleCountFor(quality)
  const nodeBudget = nodeBudgetFor(particleCount)
  const previousByChapter: string[] = [...chapterAnchors]

  for (let index = 0; nodes.length < nodeBudget; index += 1) {
    const chapter = (index % 4) as SceneChapter
    const id = `ambient-${index}`
    const kind = ambientKinds[index % ambientKinds.length]
    const chapterX = -4.8 + chapter * 3.15
    const node: SceneNode = {
      id,
      kind,
      shapeId: shapeIdByKind[kind],
      chapter,
      position: [
        chapterX + between(random, -1.25, 1.25),
        between(random, -2.4, 2.4),
        between(random, -2.2, 0.3),
      ],
      scale: between(random, 0.24, 0.58),
    }
    nodes.push(node)
    edges.push({
      from: previousByChapter[chapter],
      to: id,
      strength: between(random, 0.18, 0.48),
      chapter,
    })
    previousByChapter[chapter] = id
  }

  const particles = new Float32Array(particleCount * 3)
  for (let index = 0; index < particleCount; index += 1) {
    const offset = index * 3
    particles[offset] = between(random, -7, 7)
    particles[offset + 1] = between(random, -4, 4)
    particles[offset + 2] = between(random, -5, 0.75)
  }

  return { nodes, edges, particles }
}
