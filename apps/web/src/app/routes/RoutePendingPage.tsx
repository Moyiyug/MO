import { useEffect, useState } from 'react'

import { BrandLoader } from '@/components/ui/loading'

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
    <section className="m3-state m3-route-state" role="status" aria-live="polite">
      <BrandLoader size={40} label="正在加载工作区" className="text-m3-primary" />
      <h1 className="m3-state-title">正在加载工作区</h1>
      <p className="m3-state-desc">正在读取所需数据，请稍候。</p>
    </section>
  )
}
