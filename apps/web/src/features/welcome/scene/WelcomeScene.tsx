import { useCallback, useEffect, useMemo, useState } from 'react'
import { PerformanceMonitor } from '@react-three/drei'
import { Canvas } from '@react-three/fiber'

import { useWelcomeRuntimePolicy } from '../hooks/useWelcomeRuntimePolicy'
import { ControlledExecution } from './ControlledExecution'
import { EvidenceTrace } from './EvidenceTrace'
import { ProblemField } from './ProblemField'
import { ResearchGrid } from './ResearchGrid'
import { SceneParticles } from './ScenePrimitives'
import { createSceneModel } from './sceneModel'
import { VersionedConclusion } from './VersionedConclusion'
import { WelcomeCameraRig } from './WelcomeCameraRig'

interface WelcomeSceneProps {
  chapterProgress?: number
}

interface SceneMetrics {
  width: number
  dpr: number
}

function readSceneMetrics(): SceneMetrics {
  if (typeof window === 'undefined') return { width: 1024, dpr: 1 }
  return {
    width: window.innerWidth,
    dpr: window.devicePixelRatio,
  }
}

export default function WelcomeScene({
  chapterProgress = 0,
}: WelcomeSceneProps) {
  const [performanceFactor, setPerformanceFactor] = useState(1)
  const [metrics, setMetrics] = useState(readSceneMetrics)
  const { visible, reducedMotion, quality } = useWelcomeRuntimePolicy({
    ...metrics,
    performanceFactor,
  })
  const model = useMemo(
    () => createSceneModel(1604, quality),
    [quality],
  )
  const handlePerformanceChange = useCallback(
    ({ factor }: { factor: number }) => setPerformanceFactor(factor),
    [],
  )

  useEffect(() => {
    const handleResize = () => {
      const next = readSceneMetrics()
      setMetrics((current) =>
        current.width === next.width && current.dpr === next.dpr
          ? current
          : next,
      )
    }
    window.addEventListener('resize', handleResize)
    return () => window.removeEventListener('resize', handleResize)
  }, [])

  return (
    <Canvas
      aria-hidden="true"
      camera={{ position: [0, 0.5, 9], fov: 48, near: 0.1, far: 50 }}
      dpr={quality.dpr}
      frameloop={visible ? 'always' : 'never'}
      gl={{ alpha: true, antialias: quality.dpr <= 1.5 }}
    >
      <color attach="background" args={['#f7fbfe']} />
      <PerformanceMonitor onChange={handlePerformanceChange} />
      <ResearchGrid depthLayers={quality.depthLayers} />
      <SceneParticles
        particles={model.particles}
        opacity={reducedMotion ? 0 : 0.26}
      />
      <ProblemField model={model} chapterProgress={chapterProgress} />
      <EvidenceTrace model={model} chapterProgress={chapterProgress} />
      <ControlledExecution model={model} chapterProgress={chapterProgress} />
      <VersionedConclusion model={model} chapterProgress={chapterProgress} />
      <WelcomeCameraRig
        chapterProgress={chapterProgress}
        reducedMotion={reducedMotion}
      />
    </Canvas>
  )
}
