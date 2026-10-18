import { describe, expect, it } from 'vitest'

import { buildBranches, buildWing } from './lineArt'

describe('buildBranches', () => {
  const opts = { seed: 3, x: 100, y: 100, angle: 90, length: 100 }

  it('is deterministic and starts at the given origin', () => {
    const a = buildBranches(opts)
    expect(a).toEqual(buildBranches(opts))
    expect(a[0]).toMatchObject({ x1: 100, y1: 100, depth: 0 })
  })

  it('branches get shorter with depth and respect maxDepth', () => {
    const segs = buildBranches({ ...opts, maxDepth: 2 })
    const len = (s: (typeof segs)[number]) => Math.hypot(s.x2 - s.x1, s.y2 - s.y1)
    expect(Math.max(...segs.map((s) => s.depth))).toBeLessThanOrEqual(2)
    const byDepth = (d: number) => segs.filter((s) => s.depth === d).map(len)
    expect(Math.max(...byDepth(1))).toBeLessThan(len(segs[0]))
    expect(segs.length).toBeGreaterThan(3)
  })
})

describe('buildWing', () => {
  it('returns one four-point feather per count and mirrors by side', () => {
    const left = buildWing(500, 400, -1, 5, 200)
    const right = buildWing(500, 400, 1, 5, 200)
    expect(left).toHaveLength(5)
    expect(left[0].points.split(' ')).toHaveLength(4)
    const tipX = (f: { points: string }) => Number(f.points.split(' ')[2].split(',')[0])
    expect(tipX(left[0])).toBeLessThan(500)
    expect(tipX(right[0])).toBeGreaterThan(500)
    expect(buildWing(0, 0, 1, 0, 100)).toEqual([])
  })
})

describe('buildLayeredWing', () => {
  it('builds three deterministic rows that shrink from primary to covert', async () => {
    const { buildLayeredWing } = await import('./lineArt')
    const rows = buildLayeredWing(300)
    expect(rows.map((r) => r.row)).toEqual(['primary', 'secondary', 'covert'])
    expect(rows).toEqual(buildLayeredWing(300))
    const reach = (i: number) => Math.max(...rows[i].feathers.map((f) => f.len))
    expect(reach(0)).toBeGreaterThan(reach(1))
    expect(reach(1)).toBeGreaterThan(reach(2))
    expect(rows[0].feathers[0].rotate).toBeGreaterThan(rows[0].feathers.at(-1)!.rotate)
  })
})
