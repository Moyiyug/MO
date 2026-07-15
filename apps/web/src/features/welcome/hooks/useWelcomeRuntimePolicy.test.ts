import { act, renderHook } from '@testing-library/react'
import { useReducedMotion } from 'motion/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useWelcomeRuntimePolicy } from './useWelcomeRuntimePolicy'

vi.mock('motion/react', () => ({
  useReducedMotion: vi.fn(),
}))

function setVisibility(value: DocumentVisibilityState) {
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    value,
  })
}

describe('useWelcomeRuntimePolicy', () => {
  beforeEach(() => {
    setVisibility('visible')
    vi.mocked(useReducedMotion).mockReturnValue(false)
  })

  it('combines the motion preference with adaptive scene quality', () => {
    const { result } = renderHook(() =>
      useWelcomeRuntimePolicy({
        width: 1440,
        dpr: 2,
        performanceFactor: 1,
      }),
    )

    expect(result.current).toEqual({
      visible: true,
      reducedMotion: false,
      quality: {
        dpr: 1.75,
        particles: 900,
        depthLayers: 4,
        postprocessing: true,
      },
    })
  })

  it('updates when the page moves to the background', () => {
    const { result } = renderHook(() =>
      useWelcomeRuntimePolicy({
        width: 390,
        dpr: 3,
        performanceFactor: 1,
      }),
    )

    act(() => {
      setVisibility('hidden')
      document.dispatchEvent(new Event('visibilitychange'))
    })

    expect(result.current.visible).toBe(false)
  })

  it('uses static quality when Motion reports reduced motion', () => {
    vi.mocked(useReducedMotion).mockReturnValue(true)

    const { result } = renderHook(() =>
      useWelcomeRuntimePolicy({
        width: 1440,
        dpr: 2,
        performanceFactor: 1,
      }),
    )

    expect(result.current.reducedMotion).toBe(true)
    expect(result.current.quality).toEqual({
      dpr: 1,
      particles: 0,
      depthLayers: 1,
      postprocessing: false,
    })
  })

  it('removes its visibility listener on unmount', () => {
    const add = vi.spyOn(document, 'addEventListener')
    const remove = vi.spyOn(document, 'removeEventListener')
    const { unmount } = renderHook(() =>
      useWelcomeRuntimePolicy({
        width: 768,
        dpr: 1,
        performanceFactor: 1,
      }),
    )

    const registration = add.mock.calls.find(
      ([eventName]) => eventName === 'visibilitychange',
    )
    expect(registration).toBeDefined()

    unmount()

    expect(remove).toHaveBeenCalledWith(
      'visibilitychange',
      registration?.[1],
    )
  })
})
