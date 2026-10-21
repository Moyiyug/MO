import { createContext } from 'react'

/** The global 64px header exposes one slot; a page (the notebook) portals its title + actions into it (AUDIT A1). */
export const HeaderSlotContext = createContext<HTMLElement | null>(null)
