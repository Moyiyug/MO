import type { ReactNode } from 'react'
import { Outlet } from 'react-router-dom'

interface AgentLayoutProps {
  sidebar?: ReactNode
}

export function AgentLayout({ sidebar }: AgentLayoutProps) {
  return (
    <div className="grid min-w-0 grid-cols-1 gap-4 overflow-hidden md:grid-cols-[18rem_minmax(0,1fr)]">
      <aside
        className="min-w-0 overflow-y-auto border-b border-[var(--mo-line)] p-4 md:border-r md:border-b-0"
        aria-label="会话列表"
      >
        {sidebar}
      </aside>
      <section className="min-w-0 overflow-hidden" aria-label="Agent 对话">
        <Outlet />
      </section>
    </div>
  )
}
