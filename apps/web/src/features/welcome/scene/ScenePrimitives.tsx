import { useLayoutEffect, useMemo, useRef } from 'react'
import {
  Matrix4,
  Quaternion,
  Vector3,
  type InstancedMesh,
} from 'three'

import type {
  SceneChapter,
  SceneNode,
  SceneNodeKind,
  SceneShapeId,
  WelcomeSceneModel,
} from './sceneModel'

interface SceneLayerProps {
  model: WelcomeSceneModel
  chapter: SceneChapter
  opacity: number
}

interface SceneParticlesProps {
  particles: Float32Array
  opacity: number
}

const colorByKind: Record<SceneNodeKind, string> = {
  question: '#1251b4',
  fact: '#00c7e6',
  inference: '#0d1822',
  recommendation: '#1251b4',
  pending: '#0d1822',
  approval: '#ca8a00',
  checkpoint: '#00c7e6',
  snapshot: '#f7fbfe',
  decision: '#1251b4',
}

function ShapeGeometry({ shapeId }: { shapeId: SceneShapeId }) {
  switch (shapeId) {
    case 'question-arc':
      return <torusGeometry args={[0.27, 0.055, 6, 18]} />
    case 'fact-disc':
      return <sphereGeometry args={[0.22, 12, 8]} />
    case 'inference-triangle':
      return <coneGeometry args={[0.27, 0.46, 3]} />
    case 'recommendation-diamond':
      return <octahedronGeometry args={[0.28, 0]} />
    case 'pending-ring':
      return <ringGeometry args={[0.15, 0.27, 18]} />
    case 'approval-gate':
      return <boxGeometry args={[0.12, 0.7, 0.52]} />
    case 'checkpoint-tetra':
      return <tetrahedronGeometry args={[0.28, 0]} />
    case 'snapshot-plane':
      return <boxGeometry args={[0.52, 0.36, 0.045]} />
    case 'decision-poly':
      return <dodecahedronGeometry args={[0.25, 0]} />
  }
}

function InstancedNodeGroup({
  nodes,
  opacity,
}: {
  nodes: SceneNode[]
  opacity: number
}) {
  const meshRef = useRef<InstancedMesh>(null)
  const shapeId = nodes[0].shapeId
  const color = colorByKind[nodes[0].kind]

  useLayoutEffect(() => {
    const mesh = meshRef.current
    if (!mesh) return

    const matrix = new Matrix4()
    const position = new Vector3()
    const rotation = new Quaternion()
    const scale = new Vector3()
    nodes.forEach((node, index) => {
      position.set(...node.position)
      scale.setScalar(node.scale)
      matrix.compose(position, rotation, scale)
      mesh.setMatrixAt(index, matrix)
    })
    mesh.instanceMatrix.needsUpdate = true
    mesh.computeBoundingSphere()
  }, [nodes])

  return (
    <instancedMesh ref={meshRef} args={[undefined, undefined, nodes.length]}>
      <ShapeGeometry shapeId={shapeId} />
      <meshBasicMaterial
        color={color}
        opacity={opacity}
        transparent
        toneMapped={false}
      />
    </instancedMesh>
  )
}

function SceneNodes({ nodes, opacity }: { nodes: SceneNode[]; opacity: number }) {
  const groups = useMemo(() => {
    const byShape = new Map<SceneShapeId, SceneNode[]>()
    for (const node of nodes) {
      const group = byShape.get(node.shapeId) ?? []
      group.push(node)
      byShape.set(node.shapeId, group)
    }
    return [...byShape.values()]
  }, [nodes])

  return groups.map((group) => (
    <InstancedNodeGroup
      key={group[0].shapeId}
      nodes={group}
      opacity={opacity}
    />
  ))
}

function SceneEdges({
  model,
  chapter,
  opacity,
}: SceneLayerProps) {
  const positions = useMemo(() => {
    const nodeById = new Map(model.nodes.map((node) => [node.id, node]))
    const chapterEdges = model.edges.filter((edge) => edge.chapter === chapter)
    const coordinates = new Float32Array(chapterEdges.length * 6)

    chapterEdges.forEach((edge, index) => {
      const from = nodeById.get(edge.from)
      const to = nodeById.get(edge.to)
      if (!from || !to) return
      coordinates.set(from.position, index * 6)
      coordinates.set(to.position, index * 6 + 3)
    })
    return coordinates
  }, [chapter, model.edges, model.nodes])

  return (
    <lineSegments>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <lineBasicMaterial
        color="#1251b4"
        opacity={opacity * 0.72}
        transparent
        toneMapped={false}
      />
    </lineSegments>
  )
}

export function SceneLayer({ model, chapter, opacity }: SceneLayerProps) {
  const nodes = useMemo(
    () => model.nodes.filter((node) => node.chapter === chapter),
    [chapter, model.nodes],
  )

  return (
    <>
      <SceneEdges model={model} chapter={chapter} opacity={opacity} />
      <SceneNodes nodes={nodes} opacity={opacity} />
    </>
  )
}

export function SceneParticles({ particles, opacity }: SceneParticlesProps) {
  if (particles.length === 0) return null

  return (
    <points>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[particles, 3]} />
      </bufferGeometry>
      <pointsMaterial
        color="#1251b4"
        opacity={opacity}
        size={0.026}
        sizeAttenuation
        transparent
        toneMapped={false}
      />
    </points>
  )
}
