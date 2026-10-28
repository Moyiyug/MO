import { useEffect, useSyncExternalStore } from 'react'

/** Sessions whose approvals are rendered inline by a page (e.g. the repro workbench), so the global modal skips them. */
const sessions = new Map<string, number>()
const listeners = new Set<() => void>()
let snapshot: ReadonlySet<string> = new Set()

function emit() {
  snapshot = new Set(sessions.keys())
  listeners.forEach((l) => l())
}

export function useInlineApprovalSession(sessionId: string | null | undefined) {
  useEffect(() => {
    if (!sessionId) return
    sessions.set(sessionId, (sessions.get(sessionId) ?? 0) + 1)
    emit()
    return () => {
      const n = (sessions.get(sessionId) ?? 1) - 1
      if (n <= 0) sessions.delete(sessionId)
      else sessions.set(sessionId, n)
      emit()
    }
  }, [sessionId])
}

export function useInlineApprovalSessions(): ReadonlySet<string> {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l)
      return () => listeners.delete(l)
    },
    () => snapshot,
    () => snapshot,
  )
}
