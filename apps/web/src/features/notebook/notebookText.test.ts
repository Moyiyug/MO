import { describe, expect, it } from 'vitest'

import { codeOnFirstMention } from './notebookText'

describe('codeOnFirstMention', () => {
  it('keeps backticks only on the first mention across fragments and escapes the plain repeats', () => {
    expect(codeOnFirstMention(['`addPoint` 先选层', '再由 `addPoint` 调 `getRandomLevel`', '`max_*` 与 `max_*`'])).toEqual([
      '`addPoint` 先选层',
      '再由 addPoint 调 `getRandomLevel`',
      '`max_*` 与 max\\_\\*',
    ])
  })
})
