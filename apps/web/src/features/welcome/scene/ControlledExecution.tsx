import { SceneLayer } from './ScenePrimitives'
import { getChapterPresentation } from './scenePresentation'
import type { WelcomeSceneModel } from './sceneModel'

interface ControlledExecutionProps {
  model: WelcomeSceneModel
  chapterProgress: number
}

export function ControlledExecution({
  model,
  chapterProgress,
}: ControlledExecutionProps) {
  const presentation = getChapterPresentation(chapterProgress, 2)

  return (
    <group position={[presentation.offsetX, 0, 0]}>
      <SceneLayer model={model} chapter={2} opacity={presentation.opacity} />
    </group>
  )
}
