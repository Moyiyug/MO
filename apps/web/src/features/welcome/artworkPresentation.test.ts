import { describe, expect, it } from 'vitest'

import { getArtworkPresentation } from './artworkPresentation'

describe('getArtworkPresentation', () => {
  it('makes the active chapter the dominant normal-motion plate', () => {
    expect(
      getArtworkPresentation({
        chapterProgress: 0,
        activeChapter: 0,
        chapterIndex: 0,
        reducedMotion: false,
      }),
    ).toMatchObject({
      active: true,
      opacity: 0.88,
      scale: 1.04,
    })
  })

  it('keeps adjacent chapters as traces and hides non-adjacent chapters', () => {
    const adjacent = getArtworkPresentation({
      chapterProgress: 0,
      activeChapter: 0,
      chapterIndex: 1,
      reducedMotion: false,
    })
    const nonAdjacent = getArtworkPresentation({
      chapterProgress: 0,
      activeChapter: 0,
      chapterIndex: 2,
      reducedMotion: false,
    })

    expect(adjacent.opacity).toBeGreaterThan(0)
    expect(adjacent.opacity).toBeLessThanOrEqual(0.12)
    expect(nonAdjacent.opacity).toBe(0)
  })

  it('uses opposing angular directions for even and odd active chapters', () => {
    const even = getArtworkPresentation({
      chapterProgress: 0,
      activeChapter: 0,
      chapterIndex: 0,
      reducedMotion: false,
    })
    const odd = getArtworkPresentation({
      chapterProgress: 1 / 3,
      activeChapter: 1,
      chapterIndex: 1,
      reducedMotion: false,
    })

    expect(even.rotationDegrees).toBeGreaterThan(0)
    expect(odd.rotationDegrees).toBeLessThan(0)
  })

  it('returns one discrete plate without transforms under reduced motion', () => {
    expect(
      getArtworkPresentation({
        chapterProgress: Number.NaN,
        activeChapter: 3,
        chapterIndex: 3,
        reducedMotion: true,
      }),
    ).toEqual({
      active: true,
      opacity: 1,
      xPercent: 0,
      yPercent: 0,
      scale: 1,
      rotationDegrees: 0,
      clipPercent: 0,
    })

    expect(
      getArtworkPresentation({
        chapterProgress: 0.5,
        activeChapter: 3,
        chapterIndex: 2,
        reducedMotion: true,
      }).opacity,
    ).toBe(0)
  })

  it('clamps progress and keeps every numeric output finite', () => {
    const presentations = [
      getArtworkPresentation({
        chapterProgress: Number.NEGATIVE_INFINITY,
        activeChapter: 0,
        chapterIndex: 0,
        reducedMotion: false,
      }),
      getArtworkPresentation({
        chapterProgress: 5,
        activeChapter: 3,
        chapterIndex: 3,
        reducedMotion: false,
      }),
    ]

    for (const presentation of presentations) {
      expect(
        [
          presentation.opacity,
          presentation.xPercent,
          presentation.yPercent,
          presentation.scale,
          presentation.rotationDegrees,
          presentation.clipPercent,
        ].every(Number.isFinite),
      ).toBe(true)
    }
  })
})
