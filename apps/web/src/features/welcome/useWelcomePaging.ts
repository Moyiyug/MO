import { useCallback, useEffect, useRef, useState, type RefObject } from 'react'

export const welcomeScreenIds = [
  'welcome-opening', 'welcome-scene-problem', 'welcome-scene-evidence',
  'welcome-scene-control', 'welcome-scene-version', 'welcome-ending',
] as const

export interface WelcomePageState {
  active: number
  previous: number | null
  direction: 'forward' | 'backward'
}

export function welcomeScreenProps(page: WelcomePageState | undefined, index: number) {
  if (!page) return {}
  return {
    'data-screen-state': page.active === index ? 'current' : page.previous === index ? 'leaving' : 'hidden',
    'aria-hidden': page.active !== index,
    inert: page.active !== index,
  } as const
}

/** One desktop gesture advances one scene; the old scene stays mounted for its exit. */
export function useWelcomePaging(rootRef: RefObject<HTMLDivElement | null>, reducedMotion: boolean) {
  const [page, setPage] = useState<WelcomePageState>(() => {
    const id = window.location.hash.slice(1)
    const index = welcomeScreenIds.findIndex(screen => screen === id || screen === id.replace('-title', '').replace('welcome-', 'welcome-scene-'))
    return { active: Math.max(0, index), previous: null, direction: 'forward' }
  })
  const current = useRef(page.active)
  const lockedUntil = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => () => clearTimeout(timer.current), [])

  const goTo = useCallback((target: number) => {
    const next = Math.max(0, Math.min(welcomeScreenIds.length - 1, target))
    if (next === current.current || performance.now() < lockedUntil.current) return
    const previous = current.current
    const focused = document.activeElement
    if (focused instanceof HTMLElement && focused.closest('[data-screen-state]')) {
      rootRef.current?.focus({ preventScroll: true })
    }
    current.current = next
    const reduce = typeof window.matchMedia === 'function' ? window.matchMedia('(prefers-reduced-motion: reduce)').matches : reducedMotion
    lockedUntil.current = performance.now() + (reduce ? 220 : 1100)
    setPage({ active: next, previous: reduce ? null : previous, direction: next > previous ? 'forward' : 'backward' })
    clearTimeout(timer.current)
    if (!reduce) timer.current = setTimeout(() => setPage(value => ({ ...value, previous: null })), 1100)
  }, [reducedMotion, rootRef])

  useEffect(() => {
    const root = rootRef.current
    if (!root) return
    let lastWheel = 0
    let accumulated = 0
    let consumed = false
    const wheel = (event: WheelEvent) => {
      if (event.ctrlKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return
      if ((event.target as Element).closest('.poster-nav')) return
      event.preventDefault()
      const now = performance.now()
      if (now - lastWheel > 180) { accumulated = 0; consumed = false }
      lastWheel = now
      if (now < lockedUntil.current || consumed) return
      const delta = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? root.clientHeight : 1)
      if (Math.sign(delta) !== Math.sign(accumulated)) accumulated = 0
      accumulated += delta
      if (Math.abs(accumulated) < 45) return
      consumed = true
      goTo(current.current + Math.sign(accumulated))
    }
    const key = (event: KeyboardEvent) => {
      const target = event.target as Element
      if (event.ctrlKey || event.metaKey || event.altKey || target.closest('input, textarea, select, button, a, [contenteditable="true"], .poster-nav')) return
      if (!root.contains(target) && target !== document.body && target !== root.closest('main')) return
      let next: number
      if (['ArrowDown', 'PageDown', ' '].includes(event.key)) next = current.current + (event.shiftKey ? -1 : 1)
      else if (['ArrowUp', 'PageUp'].includes(event.key)) next = current.current - 1
      else if (event.key === 'Home') next = 0
      else if (event.key === 'End') next = welcomeScreenIds.length - 1
      else return
      event.preventDefault()
      if (!event.repeat) goTo(next)
    }
    root.addEventListener('wheel', wheel, { passive: false })
    document.addEventListener('keydown', key)
    return () => {
      root.removeEventListener('wheel', wheel)
      document.removeEventListener('keydown', key)
    }
  }, [goTo, rootRef])

  return { page, goTo }
}
