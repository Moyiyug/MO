import { useLocation } from 'react-router-dom'
import { create } from 'zustand'

import type { ReproHistoryQuery } from '@/api/repro'
import { routePaths } from '@/app/routePaths'

type HistoryPosition = { href: string; scroll: number; selected?: string; previous: string[] }
export const useReproHistoryPosition = create<HistoryPosition | undefined>(() => undefined)

export function reproHistoryHref({ q, status, cursor }: ReproHistoryQuery = {}) {
  const params = new URLSearchParams({ view: 'history' })
  if (q) params.set('q', q)
  if (status) params.set('status', status)
  if (cursor) params.set('cursor', cursor)
  return `${routePaths.repro.list()}?${params}`
}

export function useReproHistoryHref() {
  const { state } = useLocation()
  const href = state?.reproHistoryHref
  return typeof href === 'string' && href.startsWith('/repro?view=history')
    ? href
    : reproHistoryHref()
}
