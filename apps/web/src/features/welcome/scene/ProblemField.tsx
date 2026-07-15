import { SceneLayer } from './ScenePrimitives'
import { getChapterPresentation } from './scenePresentation'
import type { WelcomeSceneModel } from './sceneModel'

interface ProblemFieldProps {
  model: WelcomeSceneModel
  chapterProgress: number
}

export function ProblemField({ model, chapterProgress }: ProblemFieldProps) {
  const presentation = getChapterPresentation(chapterProgress, 0)

  return (
    <group position={[presentation.offsetX, 0, 0]}>
      <SceneLayer model={model} chapter={0} opacity={presentation.opacity} />
    </group>
  )
}
