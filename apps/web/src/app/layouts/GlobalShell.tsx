import { Compass, FlaskConical, NotebookTabs, Plus, Settings, Wrench } from 'lucide-react'
import { Link, Outlet, useLocation } from 'react-router-dom'

import { RouteTransition } from '@/components/common/motion/RouteTransition'
import { MoMark } from '@/components/brand/MoLogo'

import { ConversationNavigationContext, useNavigationContext } from '../navigationContext'
import { routePaths } from '../routePaths'

/**
 * Design B (Material 3 / NotebookLM, DESIGN-B.md §5–6): an 80px navigation rail
 * beside the content column. Pages render their own top app bar.
 */
export function GlobalShell() {
  const location = useLocation()
  const { destination, create, resolveDestination } = useNavigationContext(location.key)

  return (
    <div className="mo-shell m3-shell m3-scope grid h-[100svh] min-h-0 grid-cols-[80px_minmax(0,1fr)]">
      <a className="mo-skip-link" href="#main-content">
        跳到主要内容
      </a>
      <header className="m3-rail">
        <Link className="m3-rail-logo mo-brand-link" to={routePaths.welcome()} aria-label="MO">
          <MoMark className="mo-brand-mark" weight="bold" title="" />
        </Link>
        {create && !create.inline && (
          <Link to={create.to} className="m3-rail-fab" data-list-page="true" aria-label={create.label} data-tip={create.label} data-tip-side="right">
            <Plus aria-hidden="true" strokeWidth={2} />
          </Link>
        )}
        <nav aria-label="全局导航" className="m3-rail-nav mo-global-nav">
          <Link to={routePaths.agent.list()} aria-current={destination === 'notebook' ? 'page' : undefined} className="m3-rail-item">
            <span className="m3-rail-pill" aria-hidden="true"><NotebookTabs /></span>
            笔记本
          </Link>
          <Link to={routePaths.proposals()} aria-current={destination === 'proposal' ? 'page' : undefined} className="m3-rail-item">
            <span className="m3-rail-pill" aria-hidden="true"><Compass /></span>
            开题
          </Link>
          <Link to={routePaths.tasks.list()} aria-current={destination === 'task' ? 'page' : undefined} aria-label="研究任务" className="m3-rail-item">
            <span className="m3-rail-pill" aria-hidden="true"><FlaskConical /></span>
            <span className="mo-nav-long">研究任务</span>
            <span className="mo-nav-short" aria-hidden="true">任务</span>
          </Link>
          <Link to={routePaths.repro.list()} aria-current={destination === 'repro' ? 'page' : undefined} className="m3-rail-item">
            <span className="m3-rail-pill" aria-hidden="true"><Wrench /></span>
            复现
          </Link>
          <Link to={routePaths.settings()} aria-current={destination === 'settings' ? 'page' : undefined} className="m3-rail-item">
            <span className="m3-rail-pill" aria-hidden="true"><Settings /></span>
            设置
          </Link>
        </nav>
      </header>
      <main
        id="main-content"
        tabIndex={-1}
        className="min-h-0 min-w-0 overflow-x-hidden overflow-y-auto"
      >
        {/* Query and anchor navigation belong to the mounted page workspace. */}
        <RouteTransition locationKey={location.pathname}>
          <ConversationNavigationContext.Provider value={resolveDestination}>
            <Outlet />
          </ConversationNavigationContext.Provider>
        </RouteTransition>
      </main>
    </div>
  )
}
