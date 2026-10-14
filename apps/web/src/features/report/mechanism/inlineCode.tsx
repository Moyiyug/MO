import type { ReactNode } from 'react'

/** Model text marks identifiers with `backticks` (and may escape them); show them as code. */
export function inlineCode(text: string): ReactNode[] {
  const clean = text.replace(/\\([`_*\\])/g, '$1')
  return clean.split(/`([^`]+)`/).map((part, index) => (index % 2 === 1 ? <code key={index}>{part}</code> : part))
}
