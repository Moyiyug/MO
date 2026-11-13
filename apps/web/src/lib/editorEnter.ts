import type { KeyboardEvent } from 'react'

export function shouldSubmitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>, composing: boolean) {
  return event.key === 'Enter' &&
    !event.shiftKey &&
    !composing &&
    !event.nativeEvent.isComposing &&
    event.nativeEvent.keyCode !== 229 &&
    !window.matchMedia?.('(pointer: coarse)').matches
}
