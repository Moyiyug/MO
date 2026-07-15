import { useMemo } from 'react'
import { useReducedMotion } from 'motion/react'

import {
  getSceneQuality,
  type SceneQualityInput,
} from '../scene/performancePolicy'
import { usePageVisibility } from './usePageVisibility'

export type WelcomeRuntimePolicyInput = Omit<
  SceneQualityInput,
  'reducedMotion'
>

export function useWelcomeRuntimePolicy(input: WelcomeRuntimePolicyInput) {
  const visible = usePageVisibility()
  const reducedMotion = useReducedMotion() === true
  const { dpr, performanceFactor, width } = input
  const quality = useMemo(
    () => getSceneQuality({ dpr, performanceFactor, width, reducedMotion }),
    [dpr, performanceFactor, reducedMotion, width],
  )

  return useMemo(
    () => ({ visible, reducedMotion, quality }),
    [quality, reducedMotion, visible],
  )
}
