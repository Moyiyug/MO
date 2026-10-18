import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { useActiveSection } from './useActiveSection'

function place(tops: Record<string, number>) {
  for (const [id, top] of Object.entries(tops)) {
    const element = document.getElementById(id)!
    element.getBoundingClientRect = () => ({ top } as DOMRect)
  }
}

async function scrollTo(tops: Record<string, number>) {
  place(tops)
  await act(async () => {
    document.dispatchEvent(new Event('scroll'))
    await new Promise((resolve) => setTimeout(resolve, 100))
  })
}

describe('useActiveSection', () => {
  afterEach(() => {
    document.body.replaceChildren()
  })

  it('selects the first section at the top of the page', () => {
    document.body.innerHTML = '<div id="one"></div><div id="two"></div><div id="x"></div>'
    place({ one: 300, two: 900, x: 1500 })
    const { result } = renderHook(() => useActiveSection(['one', 'two', 'x']))
    expect(result.current).toBe('one')
  })

  it('updates when scrolling down and back up', async () => {
    document.body.innerHTML = '<div id="one"></div><div id="two"></div><div id="mech"></div>'
    place({ one: 300, two: 900, mech: 1500 })
    const { result } = renderHook(() => useActiveSection(['one', 'two', 'mech']))
    await scrollTo({ one: -1500, two: -900, mech: 50 })
    expect(result.current).toBe('mech')
    await scrollTo({ one: -300, two: 100, mech: 700 })
    expect(result.current).toBe('two')
    await scrollTo({ one: 300, two: 900, mech: 1500 })
    expect(result.current).toBe('one')
  })

  it('works when the ids are not in document order', async () => {
    document.body.innerHTML = '<div id="one"></div><div id="two"></div><div id="mech"></div>'
    place({ one: 300, two: 900, mech: 600 })
    const { result } = renderHook(() => useActiveSection(['one', 'two', 'mech']))
    expect(result.current).toBe('one')
    await scrollTo({ one: -500, two: 100, mech: -200 })
    expect(result.current).toBe('two')
  })
})
