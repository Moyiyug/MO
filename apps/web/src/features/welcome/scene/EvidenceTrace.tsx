import { SceneLayer } from './ScenePrimitives'
import { getChapterPresentation } from './scenePresentation'
import type { WelcomeSceneModel } from './sceneModel'

interface EvidenceTraceProps {
  model: WelcomeSceneModel
  chapterProgress: number
}

export function EvidenceTrace({ model, chapterProgress }: EvidenceTraceProps) {
  const presentation = getChapterPresentation(chapterProgress, 1)

  return (
    <group position={[presentation.offsetX, 0, 0]}>
      <SceneLayer model={model} chapter={1} opacity={presentation.opacity} />
    </group>
  )
}
