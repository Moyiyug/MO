import { useEffect, useState } from 'react'

import type { NodeStatus } from '@/types/enums'

// Earliest moment each node was seen running. Shared by the node card, timeline, and drawer.
// A route change renders the step as pending until events replay; that gap must not forget the start.
const startedAt = new Map<string, number>()

const DONE = new Set<NodeStatus>(['completed', 'failed', 'skipped'])

export type ElapsedPhase = 'running' | 'hold' | 'done'

export function elapsedPhase(status: NodeStatus | undefined): ElapsedPhase {
  if (status === 'running') return 'running'
  if (status && DONE.has(status)) return 'done'
  return 'hold'
}

/** Keep the earliest running timestamp. A later progress event must not move the clock forward. */
export function noteNodeElapsed(nodeId: string, status: NodeStatus, createdAt?: string | null): void {
  if (status === 'running') {
    const parsed = createdAt ? Date.parse(createdAt) : Number.NaN
    const stamp = Number.isFinite(parsed) ? parsed : Date.now()
    const prev = startedAt.get(nodeId)
    if (prev === undefined || stamp < prev) startedAt.set(nodeId, stamp)
    return
  }
  if (DONE.has(status)) startedAt.delete(nodeId)
}

export function resetElapsedClock(): void {
  startedAt.clear()
}

/** Seconds since this node started running, ticking once a second. Null unless it is running. */
export function useElapsed(phase: ElapsedPhase, key = '_'): number | null {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (phase === 'done') {
      startedAt.delete(key)
      return
    }
    if (phase !== 'running') return
    if (!startedAt.has(key)) startedAt.set(key, Date.now())
    setNow(Date.now())
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [phase, key])
  if (phase !== 'running') return null
  const start = startedAt.get(key) ?? now
  return Math.max(0, Math.floor((now - start) / 1000))
}

export function formatElapsed(seconds: number): string {
  return `${Math.floor(seconds / 60)}分${String(seconds % 60).padStart(2, '0')}秒`
}
