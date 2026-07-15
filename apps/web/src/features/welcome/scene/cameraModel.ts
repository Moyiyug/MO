export interface CameraPose {
  position: readonly [number, number, number]
  target: readonly [number, number, number]
}

const cameraPoses: readonly CameraPose[] = [
  { position: [0, 0.5, 9], target: [-2, 0, 0] },
  { position: [1, 0.3, 8], target: [-0.8, 0, -0.4] },
  { position: [0.5, 0.8, 7.5], target: [1.5, 0, -0.5] },
  { position: [0, 0.5, 8.5], target: [3.5, 0, -0.8] },
]

const cameraRolls = [-0.018, 0.024, -0.014, 0.02] as const

function interpolate(a: number, b: number, amount: number) {
  return a + (b - a) * amount
}

export function getCameraDriftX(
  elapsedSeconds: number,
  reducedMotion: boolean,
) {
  if (reducedMotion || !Number.isFinite(elapsedSeconds)) return 0
  return Math.sin(elapsedSeconds * 0.85) * 0.07
}

export function getCameraDriftY(
  elapsedSeconds: number,
  reducedMotion: boolean,
) {
  if (reducedMotion || !Number.isFinite(elapsedSeconds)) return 0
  return Math.sin(elapsedSeconds * 0.65) * 0.045
}

export function getCameraRoll(
  chapterProgress: number,
  reducedMotion: boolean,
) {
  if (reducedMotion) return 0
  const progress = Math.min(
    1,
    Math.max(0, Number.isFinite(chapterProgress) ? chapterProgress : 0),
  )
  const scaled = progress * (cameraRolls.length - 1)
  const fromIndex = Math.floor(scaled)
  const toIndex = Math.min(cameraRolls.length - 1, fromIndex + 1)

  return interpolate(
    cameraRolls[fromIndex],
    cameraRolls[toIndex],
    scaled - fromIndex,
  )
}

export function getCameraPose(
  chapterProgress: number,
  reducedMotion: boolean,
): CameraPose {
  const progress = Math.min(
    1,
    Math.max(0, Number.isFinite(chapterProgress) ? chapterProgress : 0),
  )
  const scaled = progress * (cameraPoses.length - 1)

  if (reducedMotion) {
    return cameraPoses[Math.round(scaled)]
  }

  const fromIndex = Math.floor(scaled)
  const toIndex = Math.min(cameraPoses.length - 1, fromIndex + 1)
  const amount = scaled - fromIndex
  const from = cameraPoses[fromIndex]
  const to = cameraPoses[toIndex]

  return {
    position: [
      interpolate(from.position[0], to.position[0], amount),
      interpolate(from.position[1], to.position[1], amount),
      interpolate(from.position[2], to.position[2], amount),
    ],
    target: [
      interpolate(from.target[0], to.target[0], amount),
      interpolate(from.target[1], to.target[1], amount),
      interpolate(from.target[2], to.target[2], amount),
    ],
  }
}
