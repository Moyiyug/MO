import { useEffect, useState } from 'react'

export function useActiveSection(ids: string[]): string | null {
  const [observed, setObserved] = useState<string | null>(null)
  const key = ids.join('|')

  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return
    const current = key ? key.split('|') : []
    const observer = new IntersectionObserver((entries) => {
      const visible = entries.find((entry) => entry.isIntersecting)
      if (visible?.target.id) setObserved(visible.target.id)
    }, { rootMargin: '-96px 0px -60% 0px', threshold: 0 })
    for (const id of current) {
      const element = document.getElementById(id)
      if (element) observer.observe(element)
    }
    return () => observer.disconnect()
  }, [key])

  return observed && ids.includes(observed) ? observed : (ids[0] ?? null)
}
