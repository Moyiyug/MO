import { useEffect, useState } from 'react'

// First moment each node was seen running. Shared by the node card and the drawer so both agree,
// and kept across remounts (opening the drawer must not restart the timer at 0).
const startedAt = new Map<string, number>()

/** Seconds since `active` first turned true for `key`, ticking once a second. Null while inactive. */
export function useElapsed(active: boolean, key = '_'): number | null {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) {
      startedAt.delete(key)
      return
    }
    if (!startedAt.has(key)) startedAt.set(key, Date.now())
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [active, key])
  if (!active) return null
  return Math.max(0, Math.floor((now - (startedAt.get(key) ?? now)) / 1000))
}

export function formatElapsed(seconds: number): string {
  return `${Math.floor(seconds / 60)}分${String(seconds % 60).padStart(2, '0')}秒`
}
