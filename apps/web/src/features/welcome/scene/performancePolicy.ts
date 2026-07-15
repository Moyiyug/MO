export interface SceneQualityInput {
  width: number
  dpr: number
  reducedMotion: boolean
  performanceFactor: number
}

export interface SceneQuality {
  dpr: number
  particles: number
  depthLayers: number
  postprocessing: boolean
}

interface QualityProfile {
  dprCap: number
  particles: number
  depthLayers: number
  postprocessing: boolean
}

const PERFORMANCE_FLOOR = 0.65

function finiteOr(value: number, fallback: number) {
  return Number.isFinite(value) ? value : fallback
}

function profileForWidth(width: number): QualityProfile {
  if (width < 640) {
    return {
      dprCap: 1,
      particles: 180,
      depthLayers: 2,
      postprocessing: false,
    }
  }

  if (width < 1024) {
    return {
      dprCap: 1.5,
      particles: 360,
      depthLayers: 3,
      postprocessing: true,
    }
  }

  return {
    dprCap: 1.75,
    particles: 900,
    depthLayers: 4,
    postprocessing: true,
  }
}

export function getSceneQuality(input: SceneQualityInput): SceneQuality {
  if (input.reducedMotion) {
    return {
      dpr: 1,
      particles: 0,
      depthLayers: 1,
      postprocessing: false,
    }
  }

  const width = Math.max(0, finiteOr(input.width, 0))
  const sourceDpr = Math.max(1, finiteOr(input.dpr, 1))
  const performanceFactor = Math.min(
    1,
    Math.max(0, finiteOr(input.performanceFactor, 0)),
  )
  const profile = profileForWidth(width)
  const lowPerformance = performanceFactor < PERFORMANCE_FLOOR
  const dprCap = lowPerformance
    ? Math.min(profile.dprCap, 1.25)
    : profile.dprCap

  return {
    dpr: Math.min(sourceDpr, dprCap),
    particles: profile.particles,
    depthLayers: lowPerformance
      ? Math.min(profile.depthLayers, 2)
      : profile.depthLayers,
    postprocessing: profile.postprocessing && !lowPerformance,
  }
}
