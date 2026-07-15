import { describe, expect, it } from 'vitest'

import { mapWelcomeProgress } from './useWelcomeProgress'

describe('mapWelcomeProgress', () => {
  it.each([
    [0, 0],
    [0.249_999, 0],
    [0.25, 1],
    [0.499_999, 1],
    [0.5, 2],
    [0.749_999, 2],
    [0.75, 3],
    [1, 3],
  ])('maps ratio %f to chapter %i', (ratio, activeChapter) => {
    expect(mapWelcomeProgress(ratio, false)).toEqual({
      progress: ratio,
      activeChapter,
    })
  })

  it('clamps invalid and out-of-range ratios', () => {
    expect(mapWelcomeProgress(-1, false)).toEqual({
      progress: 0,
      activeChapter: 0,
    })
    expect(mapWelcomeProgress(2, false)).toEqual({
      progress: 1,
      activeChapter: 3,
    })
    expect(mapWelcomeProgress(Number.NaN, false)).toEqual({
      progress: 0,
      activeChapter: 0,
    })
  })

  it.each([
    [0.1, 0, 0],
    [0.3, 1, 1 / 3],
    [0.6, 2, 2 / 3],
    [0.9, 3, 1],
  ])(
    'uses a discrete chapter pose at ratio %f under reduced motion',
    (ratio, activeChapter, progress) => {
      expect(mapWelcomeProgress(ratio, true)).toEqual({
        progress,
        activeChapter,
      })
    },
  )
})
