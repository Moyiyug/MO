import { describe, expect, it } from 'vitest'

import { CHAPTER_POSES } from './chapterPose'
import {
  HEX_ARRAY_BOUNDS,
  HEX_ARRAY_ORIGIN,
  arrayCentroid,
  centerCellCenter,
  distance,
  graphicCenterOrigin,
  hexArrayDegrees,
  hexArrayScale,
  prismCenter,
  prismLocalCenter,
  rotateAround,
} from './hexArrayGeometry'

const NODE_TURNS = [0, 10, 20, 30, 40, 50, 60]

describe('hex array alignment', () => {
  it('places the fill-box origin on the prism, not on the box midpoint', () => {
    const origin = graphicCenterOrigin()
    const width = HEX_ARRAY_BOUNDS.maxX - HEX_ARRAY_BOUNDS.minX
    const height = HEX_ARRAY_BOUNDS.maxY - HEX_ARRAY_BOUNDS.minY
    const landed = {
      x: HEX_ARRAY_BOUNDS.minX + (origin.x / 100) * width,
      y: HEX_ARRAY_BOUNDS.minY + (origin.y / 100) * height,
    }

    expect(distance(landed, prismLocalCenter())).toBeLessThan(1)
    expect(distance(HEX_ARRAY_ORIGIN, origin)).toBe(0)
    // Three outer hexes pull the axis-aligned box off the prism. Chapter 1 already
    // looks aligned because the centre cell, not that box, sits on the prism.
    expect(Math.abs(HEX_ARRAY_BOUNDS.cy)).toBeGreaterThan(1)
  })

  it('keeps the array centre on the prism for every chapter pose and intermediate turn', () => {
    const prism = prismLocalCenter()
    const restCentroid = arrayCentroid(0, 1, 'graphic')

    for (const nodeTurn of NODE_TURNS) {
      const centre = centerCellCenter(nodeTurn, 1, 'graphic')
      expect(distance(centre, prism)).toBeLessThan(1)

      const centroid = arrayCentroid(nodeTurn, 1, 'graphic')
      const expected = rotateAround(restCentroid, hexArrayDegrees(nodeTurn), prism)
      expect(distance(centroid, expected)).toBeLessThan(1)
    }

    for (const pose of Object.values(CHAPTER_POSES)) {
      const scale = hexArrayScale(pose.shardOpen)
      const centre = centerCellCenter(pose.nodeTurn, scale, 'graphic')
      const visual = prismCenter(pose.shardLift)

      expect(distance(centre, prism)).toBeLessThan(1)
      expect(Math.abs(distance(centre, visual) - pose.shardLift)).toBeLessThan(1)
    }
  })

  it('shows that a corner or fill-box midpoint origin walks off the prism', () => {
    const pose = CHAPTER_POSES[3]
    const scale = hexArrayScale(pose.shardOpen)
    const prism = prismLocalCenter()

    expect(distance(centerCellCenter(pose.nodeTurn, scale, 'corner'), prism)).toBeGreaterThan(1)
    expect(
      distance(centerCellCenter(pose.nodeTurn, scale, 'fill-center'), prism),
    ).toBeGreaterThan(1)
  })
})
