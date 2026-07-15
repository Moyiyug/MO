import { describe, expect, it } from 'vitest'

import { getSceneQuality } from './performancePolicy'

describe('getSceneQuality', () => {
  it('uses the bounded mobile profile under low performance', () => {
    expect(
      getSceneQuality({
        width: 390,
        dpr: 3,
        reducedMotion: false,
        performanceFactor: 0.4,
      }),
    ).toEqual({
      dpr: 1,
      particles: 180,
      depthLayers: 2,
      postprocessing: false,
    })
  })

  it('forces a static profile when reduced motion is requested', () => {
    expect(
      getSceneQuality({
        width: 1440,
        dpr: 2,
        reducedMotion: true,
        performanceFactor: 1,
      }),
    ).toEqual({
      dpr: 1,
      particles: 0,
      depthLayers: 1,
      postprocessing: false,
    })
  })

  it.each([
    [639, 1, 180, 2, false],
    [640, 1.5, 360, 3, true],
    [1023, 1.5, 360, 3, true],
    [1024, 1.75, 900, 4, true],
  ])(
    'applies the explicit width boundary at %i px',
    (width, dpr, particles, depthLayers, postprocessing) => {
      expect(
        getSceneQuality({
          width,
          dpr: 3,
          reducedMotion: false,
          performanceFactor: 1,
        }),
      ).toEqual({ dpr, particles, depthLayers, postprocessing })
    },
  )

  it('disables expensive depth and postprocessing below the performance floor', () => {
    expect(
      getSceneQuality({
        width: 1600,
        dpr: 2,
        reducedMotion: false,
        performanceFactor: 0.649,
      }),
    ).toEqual({
      dpr: 1.25,
      particles: 900,
      depthLayers: 2,
      postprocessing: false,
    })
  })

  it('clamps unsafe browser measurements to deterministic values', () => {
    expect(
      getSceneQuality({
        width: Number.NaN,
        dpr: Number.POSITIVE_INFINITY,
        reducedMotion: false,
        performanceFactor: Number.NaN,
      }),
    ).toEqual({
      dpr: 1,
      particles: 180,
      depthLayers: 2,
      postprocessing: false,
    })
  })
})
