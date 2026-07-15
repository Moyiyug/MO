import { useEffect, useState, type RefObject } from 'react'

export type WelcomeChapterIndex = 0 | 1 | 2 | 3

export interface WelcomeProgress {
  progress: number
  activeChapter: WelcomeChapterIndex
}

export function mapWelcomeProgress(
  scrollRatio: number,
  reducedMotion: boolean,
): WelcomeProgress {
  const ratio = Math.min(
    1,
    Math.max(0, Number.isFinite(scrollRatio) ? scrollRatio : 0),
  )
  const activeChapter = Math.min(
    3,
    Math.floor(ratio * 4),
  ) as WelcomeChapterIndex

  return {
    progress: reducedMotion ? activeChapter / 3 : ratio,
    activeChapter,
  }
}

export function useWelcomeProgress(
  containerRef: RefObject<HTMLElement | null>,
  reducedMotion: boolean,
) {
  const [state, setState] = useState<WelcomeProgress>(() =>
    mapWelcomeProgress(0, reducedMotion),
  )

  useEffect(() => {
    const container = containerRef.current
    if (!container) return

    const scrollRoot = container.closest('main')
    const eventTarget: Element | Window = scrollRoot ?? window
    let frame = 0

    const update = () => {
      frame = 0
      const bounds = container.getBoundingClientRect()
      const viewportHeight = scrollRoot?.clientHeight || window.innerHeight
      const scrollDistance = Math.max(1, bounds.height - viewportHeight)
      setState(
        mapWelcomeProgress(-bounds.top / scrollDistance, reducedMotion),
      )
    }
    const scheduleUpdate = () => {
      if (frame !== 0) return
      frame = window.requestAnimationFrame(update)
    }

    update()
    eventTarget.addEventListener('scroll', scheduleUpdate, { passive: true })
    window.addEventListener('resize', scheduleUpdate, { passive: true })
    return () => {
      eventTarget.removeEventListener('scroll', scheduleUpdate)
      window.removeEventListener('resize', scheduleUpdate)
      if (frame !== 0) window.cancelAnimationFrame(frame)
    }
  }, [containerRef, reducedMotion])

  return state
}
