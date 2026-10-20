import { useContext, type ReactNode } from 'react'
import { createPortal } from 'react-dom'

import { HeaderSlotContext } from './headerSlotContext'


/** Render children into the global header; when no shell is mounted (tests, embeds), render in place. */
export function HeaderPortal({ children, fallbackClassName }: { children: ReactNode; fallbackClassName?: string }) {
  const slot = useContext(HeaderSlotContext)
  if (slot) return createPortal(children, slot)
  return <div className={fallbackClassName}>{children}</div>
}
