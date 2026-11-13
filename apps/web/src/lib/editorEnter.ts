import type { KeyboardEvent } from 'react'

export function isCompositionKey(event: KeyboardEvent, composing: boolean) {
  return composing || event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229
}

export function shouldSubmitOnEnter(event: KeyboardEvent, composing: boolean) {
  return event.key === 'Enter' &&
    !event.shiftKey &&
    !isCompositionKey(event, composing) &&
    !window.matchMedia?.('(pointer: coarse)').matches
}
