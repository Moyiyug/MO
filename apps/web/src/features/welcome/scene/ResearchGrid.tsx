import { useMemo } from 'react'

interface ResearchGridProps {
  depthLayers: number
}

export function ResearchGrid({ depthLayers }: ResearchGridProps) {
  const positions = useMemo(() => {
    const layers = Math.max(1, Math.min(4, Math.floor(depthLayers)))
    const linesPerAxis = 13
    const pointsPerLayer = linesPerAxis * 2 * 2
    const coordinates = new Float32Array(layers * pointsPerLayer * 3)
    let cursor = 0

    for (let layer = 0; layer < layers; layer += 1) {
      const extent = 7 - layer * 0.65
      const z = -2.4 - layer * 0.7
      for (let line = 0; line < linesPerAxis; line += 1) {
        const position = -extent + (line / (linesPerAxis - 1)) * extent * 2
        coordinates.set([position, -3.4, z, position, 3.4, z], cursor)
        cursor += 6
        coordinates.set([-extent, position / 2, z, extent, position / 2, z], cursor)
        cursor += 6
      }
    }
    return coordinates
  }, [depthLayers])

  return (
    <lineSegments>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <lineBasicMaterial
        color="#1251b4"
        opacity={0.16}
        transparent
        toneMapped={false}
      />
    </lineSegments>
  )
}
