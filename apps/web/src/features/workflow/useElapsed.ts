import { useEffect, useState } from 'react'

/** Seconds since `active` last turned true, ticking once a second. Null while inactive. */
export function useElapsed(active: boolean): number | null {
  const [seconds, setSeconds] = useState<number | null>(null)
  useEffect(() => {
    if (!active) {
      setSeconds(null)
      return
    }
    const startedAt = Date.now()
    setSeconds(0)
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - startedAt) / 1000)), 1000)
    return () => window.clearInterval(timer)
  }, [active])
  return seconds
}

export function formatElapsed(seconds: number): string {
  return `${Math.floor(seconds / 60)}分${String(seconds % 60).padStart(2, '0')}秒`
}
