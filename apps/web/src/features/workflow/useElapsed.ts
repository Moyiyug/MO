import { useEffect, useSyncExternalStore } from 'react'

import { useWorkflowStore } from '@/stores/workflowStore'
import type { NodeStatus } from '@/types/enums'

// Start of the current running segment for each (task, node). Shared by the node card, timeline, and drawer.
// Keyed by task as well as node: node ids such as `report_writer` repeat in every task, so a node-only key
// leaked one task's clock into another. A route change renders the step as pending until events replay;
// that gap must not forget the start.
const startedAt = new Map<string, number>()
// Last status seen per key, so a node that leaves `running` (waiting_user, pending, retry) starts a fresh
// segment when it runs again instead of counting the hours it spent waiting for approval.
const lastStatus = new Map<string, NodeStatus>()

const DONE = new Set<NodeStatus>(['completed', 'failed', 'skipped'])

export type ElapsedPhase = 'running' | 'hold' | 'done'

export function elapsedPhase(status: NodeStatus | undefined): ElapsedPhase {
  if (status === 'running') return 'running'
  if (status && DONE.has(status)) return 'done'
  return 'hold'
}

function clockKey(taskId: string | null | undefined, nodeId: string): string {
  return `${taskId ?? '_'}::${nodeId}`
}

/** Record a node event. Within one running segment keep the earliest stamp; a new segment restarts the clock. */
export function noteNodeElapsed(
  nodeId: string,
  status: NodeStatus,
  createdAt?: string | null,
  taskId?: string | null,
): void {
  const key = clockKey(taskId, nodeId)
  const prevStatus = lastStatus.get(key)
  lastStatus.set(key, status)
  if (status === 'running') {
    const parsed = createdAt ? Date.parse(createdAt) : Number.NaN
    const stamp = Number.isFinite(parsed) ? parsed : Date.now()
    const prev = startedAt.get(key)
    if (prev === undefined || prevStatus !== 'running' || stamp < prev) startedAt.set(key, stamp)
    return
  }
  startedAt.delete(key)
}

export function resetElapsedClock(): void {
  startedAt.clear()
  lastStatus.clear()
}

// One shared 1 s clock for every running timer. Subscribing refreshes it, so a node that re-enters
// `running` never reads a stale tick from before it paused.
let clockNow = Date.now()
const clockListeners = new Set<() => void>()
let clockTimer: number | undefined

function subscribeClock(listener: () => void): () => void {
  clockNow = Date.now()
  clockListeners.add(listener)
  if (clockTimer === undefined) {
    clockTimer = window.setInterval(() => {
      clockNow = Date.now()
      clockListeners.forEach((l) => l())
    }, 1000)
  }
  return () => {
    clockListeners.delete(listener)
    if (clockListeners.size === 0 && clockTimer !== undefined) {
      window.clearInterval(clockTimer)
      clockTimer = undefined
    }
  }
}
const subscribeIdle = () => () => {}
const readClock = () => clockNow

/** Seconds since this node started running, ticking once a second. Null unless it is running. */
export function useElapsed(phase: ElapsedPhase, nodeId = '_'): number | null {
  const taskId = useWorkflowStore((s) => s.taskId)
  const key = clockKey(taskId, nodeId)
  const running = phase === 'running'
  const now = useSyncExternalStore(running ? subscribeClock : subscribeIdle, readClock)
  useEffect(() => {
    if (running && !startedAt.has(key)) startedAt.set(key, clockNow)
  }, [running, key])
  if (!running) return null
  const start = startedAt.get(key) ?? now
  return Math.max(0, Math.floor((now - start) / 1000))
}

export function formatElapsed(seconds: number): string {
  return `${Math.floor(seconds / 60)}分${String(seconds % 60).padStart(2, '0')}秒`
}
