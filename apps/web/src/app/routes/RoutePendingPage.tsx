import { useEffect, useState } from 'react'

/** Fast loads show nothing: the notice only appears when loading takes longer than this. */
export const PENDING_DELAY_MS = 250

export function RoutePendingPage({ delayMs = PENDING_DELAY_MS }: { delayMs?: number } = {}) {
  const [visible, setVisible] = useState(delayMs <= 0)
  useEffect(() => {
    if (delayMs <= 0) return
    const timer = window.setTimeout(() => setVisible(true), delayMs)
    return () => window.clearTimeout(timer)
  }, [delayMs])
  if (!visible) return <div role="status" aria-live="polite" aria-busy="true" className="min-h-[40vh]" />
  return (
    <section
      className="mo-blueprint-panel mx-auto my-8 max-w-2xl space-y-2 p-6"
      role="status"
      aria-live="polite"
    >
      <h1 className="text-xl font-semibold text-slate-950">正在加载工作区</h1>
      <p className="text-sm leading-6 text-slate-600">正在读取所需数据，请稍候。</p>
    </section>
  )
}
