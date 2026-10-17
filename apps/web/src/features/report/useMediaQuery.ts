import { useCallback, useSyncExternalStore } from 'react'

function mediaMatches(query: string): boolean {
  return typeof window.matchMedia === 'function' ? window.matchMedia(query).matches : false
}

function getServerSnapshot(): boolean {
  return false
}

/** `window.matchMedia` 不可用时恒为 false（jsdom 默认如此）。 */
export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback((onStoreChange: () => void) => {
    if (typeof window.matchMedia !== 'function') return () => undefined
    const media = window.matchMedia(query)
    media.addEventListener('change', onStoreChange)
    return () => media.removeEventListener('change', onStoreChange)
  }, [query])
  const getSnapshot = useCallback(() => mediaMatches(query), [query])
  return useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot)
}
