import { describe, expect, it } from 'vitest'

import { getChapterPresentation } from './scenePresentation'

describe('getChapterPresentation', () => {
  it.each([
    [0, 0],
    [1 / 3, 1],
    [2 / 3, 2],
    [1, 3],
  ])('fully presents chapter %i at its anchor', (progress, chapter) => {
    expect(getChapterPresentation(progress, chapter)).toEqual({
      opacity: 1,
      offsetX: 0,
    })
  })

  it('keeps distant chapters faint and spatially separated', () => {
    expect(getChapterPresentation(1, 0)).toEqual({
      opacity: 0.08,
      offsetX: -1.05,
    })
  })

  it('clamps progress without overshooting the composition', () => {
    expect(getChapterPresentation(-1, 0)).toEqual(
      getChapterPresentation(0, 0),
    )
    expect(getChapterPresentation(2, 3)).toEqual(
      getChapterPresentation(1, 3),
    )
  })
})
