import { useEffect, useState } from 'react'

const OFFSET = 120

/** 滚动位置决定当前章节：取顶部已越过 OFFSET 的最后一个；页面顶部（都没越过）取文档中最靠前的。 */
export function pickActiveId(ids: string[]): string | null {
  let best: { id: string; top: number } | null = null
  let first: { id: string; top: number } | null = null
  for (const id of ids) {
    const element = document.getElementById(id)
    if (!element) continue
    const top = element.getBoundingClientRect().top
    if (!first || top < first.top) first = { id, top }
    if (top <= OFFSET && (!best || top > best.top)) best = { id, top }
  }
  return (best ?? first)?.id ?? null
}

export function useActiveSection(ids: string[]): string | null {
  const [observed, setObserved] = useState<string | null>(null)
  const key = ids.join('|')

  useEffect(() => {
    const current = key ? key.split('|') : []
    let frame: ReturnType<typeof setTimeout> | null = null
    const update = () => {
      frame = null
      setObserved(pickActiveId(current))
    }
    const schedule = () => {
      if (frame !== null) return
      frame = setTimeout(update, 40)
    }
    update()
    // capture：文章可能在内层滚动容器里滚动
    document.addEventListener('scroll', schedule, true)
    window.addEventListener('resize', schedule)
    return () => {
      document.removeEventListener('scroll', schedule, true)
      window.removeEventListener('resize', schedule)
      if (frame !== null) clearTimeout(frame)
    }
  }, [key])

  return observed && ids.includes(observed) ? observed : (ids[0] ?? null)
}
