import { useEffect, useMemo } from 'react'
import { useFrame, useThree } from '@react-three/fiber'
import { MathUtils } from 'three'

import { getCameraPose } from './cameraModel'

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

  useEffect(() => {
    if (!reducedMotion) return
    camera.position.set(...pose.position)
    camera.lookAt(...pose.target)
    camera.updateProjectionMatrix()
  }, [camera, pose, reducedMotion])

  useFrame((_, delta) => {
    if (reducedMotion) return
    camera.position.set(
      MathUtils.damp(camera.position.x, pose.position[0], 4, delta),
      MathUtils.damp(camera.position.y, pose.position[1], 4, delta),
      MathUtils.damp(camera.position.z, pose.position[2], 4, delta),
    )
    camera.lookAt(...pose.target)
  })

  return null
}
