import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useActiveSection } from './useActiveSection'

describe('useActiveSection', () => {
  afterEach(() => {
    document.body.replaceChildren()
    vi.unstubAllGlobals()
  })

  it('returns the first id when IntersectionObserver is unavailable', () => {
    vi.stubGlobal('IntersectionObserver', undefined)
    const { result } = renderHook(() => useActiveSection(['one', 'two']))
    expect(result.current).toBe('one')
  })

  it('follows the section that enters the viewport', () => {
    let callback: IntersectionObserverCallback | undefined
    vi.stubGlobal('IntersectionObserver', class {
      constructor(next: IntersectionObserverCallback) {
        callback = next
      }
      observe() {}
      disconnect() {}
      unobserve() {}
      takeRecords() { return [] }
    })
    document.body.innerHTML = '<div id="one"></div><div id="two"></div>'
    const { result } = renderHook(() => useActiveSection(['one', 'two']))

    act(() => {
      callback?.([
        { isIntersecting: false, target: document.getElementById('one')! } as unknown as IntersectionObserverEntry,
        { isIntersecting: true, target: document.getElementById('two')! } as unknown as IntersectionObserverEntry,
      ], {} as IntersectionObserver)
    })

    expect(result.current).toBe('two')
  })
})
