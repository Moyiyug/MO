import { SceneLayer } from './ScenePrimitives'
import { getChapterPresentation } from './scenePresentation'
import type { WelcomeSceneModel } from './sceneModel'

interface VersionedConclusionProps {
  model: WelcomeSceneModel
  chapterProgress: number
}

export function VersionedConclusion({
  model,
  chapterProgress,
}: VersionedConclusionProps) {
  const presentation = getChapterPresentation(chapterProgress, 3)

  return (
    <group position={[presentation.offsetX, 0, 0]}>
      <SceneLayer model={model} chapter={3} opacity={presentation.opacity} />
    </group>
  )
}
