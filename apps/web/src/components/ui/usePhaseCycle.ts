import { useEffect, useState } from 'react'

/** Cycle through phases on a timer (for waits that have no server-side stage). Stops on the last phase. */
export function usePhaseCycle(phases: string[], active: boolean, everyMs = 2600): string {
  const [index, setIndex] = useState(0)
  useEffect(() => {
    if (!active) return
    const timer = globalThis.setInterval(() => setIndex((value) => Math.min(value + 1, phases.length - 1)), everyMs)
    return () => globalThis.clearInterval(timer)
  }, [active, everyMs, phases.length])
  return phases[active ? index : 0]
}
