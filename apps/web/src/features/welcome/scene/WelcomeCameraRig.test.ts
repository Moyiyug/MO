import { describe, expect, it, vi } from 'vitest'

import { getCameraPose } from './cameraModel'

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
