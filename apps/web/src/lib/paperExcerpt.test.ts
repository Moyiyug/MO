import { describe, expect, it } from 'vitest'

import { measurementLabel, splitPaperExcerpt } from './paperExcerpt'

describe('splitPaperExcerpt', () => {
  it('separates the Chinese summary from the verbatim quote', () => {
    const out = splitPaperExcerpt('构建时 ef 从 1 增至 efConstruction。\n> The ef parameter is increased from 1 to efConstruction.')
    expect(out.summary).toBe('构建时 ef 从 1 增至 efConstruction。')
    expect(out.quote).toBe('The ef parameter is increased from 1 to efConstruction.')
    expect(out.mixedRows).toBe(false)
  })

  it('keeps plain text whole and flags the table-misparse note', () => {
    expect(splitPaperExcerpt('只有摘要').quote).toBe('')
    expect(splitPaperExcerpt('VGG-M 75.0（⚠ 这几个数字在原文中不在同一行/同一句）\n> x').mixedRows).toBe(true)
  })

  it('labels a paper-reported measurement only with at least two parts', () => {
    expect(measurementLabel({ model: 'YOLOv8x', dataset: 'COCO', metric: 'AP' })).toBe('YOLOv8x · COCO · AP')
    expect(measurementLabel({ model: 'YOLOv8x' })).toBeNull()
  })
})
