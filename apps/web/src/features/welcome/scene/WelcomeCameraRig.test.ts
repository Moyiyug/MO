import { describe, expect, it, vi } from 'vitest'

import {
  getCameraDriftX,
  getCameraDriftY,
  getCameraPose,
  getCameraRoll,
} from './cameraModel'

vi.mock('@react-three/fiber', () => ({
  useFrame: vi.fn(),
  useThree: vi.fn(),
}))

vi.mock('three', () => ({
  MathUtils: { damp: vi.fn() },
}))

describe('getCameraPose', () => {
  it('interpolates through the four fixed poses during normal motion', () => {
    const pose = getCameraPose(0.5, false)

    expect(pose.position).toEqual([0.75, 0.55, 7.75])
    expect(pose.target[0]).toBeCloseTo(0.35)
    expect(pose.target[1]).toBe(0)
    expect(pose.target[2]).toBeCloseTo(-0.45)
  })

  it('selects a discrete current pose under reduced motion', () => {
    expect(getCameraPose(0.49, true)).toEqual({
      position: [1, 0.3, 8],
      target: [-0.8, 0, -0.4],
    })
    expect(getCameraPose(0.51, true)).toEqual({
      position: [0.5, 0.8, 7.5],
      target: [1.5, 0, -0.5],
    })
  })

  it('clamps progress before selecting a pose', () => {
    expect(getCameraPose(-2, false)).toEqual({
      position: [0, 0.5, 9],
      target: [-2, 0, 0],
    })
    expect(getCameraPose(3, false)).toEqual({
      position: [0, 0.5, 8.5],
      target: [3.5, 0, -0.8],
    })
  })
})

describe('ambient camera motion', () => {
  it('changes over time while staying inside a restrained range', () => {
    const start = [getCameraDriftX(0, false), getCameraDriftY(0, false)]
    const later = [getCameraDriftX(1, false), getCameraDriftY(1, false)]

    expect(later).not.toEqual(start)
    expect(Math.abs(later[0])).toBeLessThanOrEqual(0.07)
    expect(Math.abs(later[1])).toBeLessThanOrEqual(0.045)
  })

  it('is completely static under reduced motion', () => {
    expect(getCameraDriftX(10, true)).toBe(0)
    expect(getCameraDriftY(10, true)).toBe(0)
  })
})

describe('camera roll', () => {
  it('interpolates opposing chapter angles during normal motion', () => {
    expect(getCameraRoll(0, false)).toBeCloseTo(-0.018)
    expect(getCameraRoll(1 / 3, false)).toBeGreaterThan(0)
    expect(getCameraRoll(2 / 3, false)).toBeLessThan(0)
  })

  it('removes chapter tilt under reduced motion', () => {
    expect(getCameraRoll(0.5, true)).toBe(0)
    expect(getCameraRoll(Number.NaN, false)).toBeCloseTo(-0.018)
  })
})
