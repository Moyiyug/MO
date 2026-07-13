import { PanelLeftClose, PanelLeftOpen } from 'lucide-react'
import { useCallback, useEffect, type ReactNode } from 'react'
import { Outlet } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { SupportingDrawer } from '@/components/common/SupportingDrawer'
import { ConversationSidebar } from '@/features/agent/components/ConversationSidebar'
import { useAgentUiStore } from '@/stores/agentUiStore'

interface AgentLayoutProps {
  sidebar?: ReactNode
}

const DESKTOP_MEDIA_QUERY = '(min-width: 768px)'

export function AgentLayout({ sidebar }: AgentLayoutProps) {
  const sidebarOpen = useAgentUiStore((state) => state.sidebarOpen)
  const setSidebarOpen = useAgentUiStore((state) => state.setSidebarOpen)
  const closeSidebar = useCallback(() => setSidebarOpen(false), [setSidebarOpen])
  const sidebarContent = sidebar ?? <ConversationSidebar />

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return

    const desktopMedia = window.matchMedia(DESKTOP_MEDIA_QUERY)
    const closeAtDesktop = (event: MediaQueryListEvent) => {
      if (event.matches) setSidebarOpen(false)
    }

    if (desktopMedia.matches) setSidebarOpen(false)
    desktopMedia.addEventListener('change', closeAtDesktop)
    return () => desktopMedia.removeEventListener('change', closeAtDesktop)
  }, [setSidebarOpen])

  return (
    <div className="grid min-h-[calc(100svh-4rem)] min-w-0 grid-cols-1 overflow-hidden bg-[var(--mo-paper)] md:grid-cols-[18rem_minmax(0,1fr)]">
      <div className="flex items-center justify-between border-b border-[var(--mo-line)] px-3 py-2 md:hidden">
        <span className="text-sm font-semibold">Agent 工作台</span>
        <Button
          type="button"
          size="sm"
          variant="outline"
          aria-expanded={sidebarOpen}
          aria-controls="agent-conversation-drawer"
          onClick={() => setSidebarOpen(!sidebarOpen)}
        >
          {sidebarOpen ? <PanelLeftClose aria-hidden="true" /> : <PanelLeftOpen aria-hidden="true" />}
          {sidebarOpen ? '收起会话' : '打开会话'}
        </Button>
      </div>
      <aside
        className="hidden min-h-0 min-w-0 overflow-hidden border-r border-[var(--mo-line)] bg-white/45 p-4 md:block"
        aria-label="会话列表"
      >
        {sidebarContent}
      </aside>
      <SupportingDrawer
        id="agent-conversation-drawer"
        open={sidebarOpen}
        onClose={closeSidebar}
        title="会话列表"
        className="md:hidden"
      >
        {sidebarContent}
      </SupportingDrawer>
      <section
        className="min-h-0 min-w-0 overflow-hidden md:col-start-2 md:row-start-1"
        aria-label="Agent 对话"
      >
        <Outlet />
      </section>
    </div>
  )
}
