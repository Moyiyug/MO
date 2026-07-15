import { useEffect, useMemo } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import { MathUtils } from 'three'

import {
  getCameraDriftX,
  getCameraDriftY,
  getCameraPose,
  getCameraRoll,
} from './cameraModel'

interface WelcomeCameraRigProps {
  chapterProgress: number
  reducedMotion: boolean
}

export function WelcomeCameraRig({
  chapterProgress,
  reducedMotion,
}: WelcomeCameraRigProps) {
  const camera = useThree((state) => state.camera)
  const pose = useMemo(
    () => getCameraPose(chapterProgress, reducedMotion),
    [chapterProgress, reducedMotion],
  )
  const roll = useMemo(
    () => getCameraRoll(chapterProgress, reducedMotion),
    [chapterProgress, reducedMotion],
  )

  useEffect(() => {
    if (!reducedMotion) return
    camera.position.set(...pose.position)
    camera.lookAt(...pose.target)
    camera.rotation.set(camera.rotation.x, camera.rotation.y, roll)
    camera.updateProjectionMatrix()
  }, [camera, pose, reducedMotion, roll])

  useFrame((state, delta) => {
    if (reducedMotion) return
    const driftX = getCameraDriftX(state.clock.elapsedTime, false)
    const driftY = getCameraDriftY(state.clock.elapsedTime, false)
    camera.position.set(
      MathUtils.damp(camera.position.x, pose.position[0] + driftX, 4, delta),
      MathUtils.damp(camera.position.y, pose.position[1] + driftY, 4, delta),
      MathUtils.damp(camera.position.z, pose.position[2], 4, delta),
    )
    camera.lookAt(
      pose.target[0] + driftX * 0.3,
      pose.target[1] + driftY * 0.2,
      pose.target[2],
    )
    const nextRoll = MathUtils.damp(camera.rotation.z, roll, 5, delta)
    camera.rotation.set(camera.rotation.x, camera.rotation.y, nextRoll)
  })

  return null
}
