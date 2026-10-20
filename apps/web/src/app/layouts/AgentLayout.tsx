import type { ReactNode } from 'react'
import { Outlet } from 'react-router-dom'

interface AgentLayoutProps {
  /** Optional rail (unused by the notebook layout; kept for embedding/tests). */
  sidebar?: ReactNode
}

/** Notebook workspace shell: the list page and each notebook own the full width. */
export function AgentLayout({ sidebar }: AgentLayoutProps) {
  return (
    <div className="flex h-full min-h-0 min-w-0 overflow-hidden bg-[var(--mo-paper)]">
      {sidebar ? <aside className="hidden w-72 shrink-0 border-r border-[var(--mo-line)] md:block" aria-label="笔记本列表">{sidebar}</aside> : null}
      <section className="min-h-0 min-w-0 flex-1 overflow-hidden" aria-label="笔记本">
        <Outlet />
      </section>
    </div>
  )
}
