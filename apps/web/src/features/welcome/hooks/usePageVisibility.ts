import { useSyncExternalStore } from 'react'

function getPageVisibility() {
  return typeof document === 'undefined'
    ? true
    : document.visibilityState !== 'hidden'
}

function subscribeToPageVisibility(onChange: () => void) {
  if (typeof document === 'undefined') return () => undefined

  document.addEventListener('visibilitychange', onChange)
  return () => document.removeEventListener('visibilitychange', onChange)
}

export function usePageVisibility() {
  return useSyncExternalStore(
    subscribeToPageVisibility,
    getPageVisibility,
    () => true,
  )
}
