import { describe, expect, it } from 'vitest'

import {
  buildAxisTicks,
  concentricRadii,
  generateMosaic,
  seededRandom,
} from './blueprintGeometry'

describe('buildAxisTicks', () => {
  it('builds symmetric ticks with Y2 / -Y3 style labels on major ticks only', () => {
    const ticks = buildAxisTicks({ halfLength: 120, step: 20, majorEvery: 2, prefix: 'Y' })
    expect(ticks.map((t) => t.offset)).toEqual([-120, -100, -80, -60, -40, -20, 20, 40, 60, 80, 100, 120])
    expect(ticks.find((t) => t.offset === 40)?.label).toBe('Y1')
    expect(ticks.find((t) => t.offset === 120)?.label).toBe('Y3')
    expect(ticks.find((t) => t.offset === -120)?.label).toBe('-Y3')
    expect(ticks.find((t) => t.offset === 20)?.label).toBeUndefined()
  })

  it('returns nothing for degenerate input', () => {
    expect(buildAxisTicks({ halfLength: 0, step: 10 })).toEqual([])
    expect(buildAxisTicks({ halfLength: 100, step: 0 })).toEqual([])
  })
})

describe('seededRandom', () => {
  it('is deterministic and within [0, 1)', () => {
    const a = seededRandom(7)
    const b = seededRandom(7)
    const seqA = Array.from({ length: 5 }, a)
    expect(seqA).toEqual(Array.from({ length: 5 }, b))
    expect(seqA.every((n) => n >= 0 && n < 1)).toBe(true)
    expect(seededRandom(8)()).not.toBe(seqA[0])
  })
})

describe('generateMosaic', () => {
  const options = { seed: 42, cols: 20, rows: 8, cell: 12, density: 0.7 }

  it('is deterministic for the same seed', () => {
    expect(generateMosaic(options)).toEqual(generateMosaic(options))
  })

  it('stays inside the grid and merges adjacent same-tone cells in a row', () => {
    const blocks = generateMosaic(options)
    expect(blocks.length).toBeGreaterThan(0)
    expect(blocks.length).toBeLessThan(options.cols * options.rows)
    for (const b of blocks) {
      expect(b.x).toBeGreaterThanOrEqual(0)
      expect(b.x + b.w).toBeLessThanOrEqual(options.cols * options.cell)
      expect(b.y + b.h).toBeLessThanOrEqual(options.rows * options.cell)
    }
  })

  it('produces no red blocks when redChance is 0, and no blocks at density 0', () => {
    expect(generateMosaic({ ...options, redChance: 0 }).some((b) => b.tone === 'red')).toBe(false)
    expect(generateMosaic({ ...options, density: 0 })).toEqual([])
  })
})

describe('concentricRadii', () => {
  it('spaces radii evenly', () => {
    expect(concentricRadii(3, 40, 10)).toEqual([40, 50, 60])
    expect(concentricRadii(-1, 40, 10)).toEqual([])
  })
})
