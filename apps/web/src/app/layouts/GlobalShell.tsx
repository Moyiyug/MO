import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { RouteTransition } from '@/components/common/motion/RouteTransition'
import { routePaths } from '../routePaths'
import { MoLockup } from '@/components/brand/MoLogo'

export function GlobalShell() {
  const location = useLocation()

  return (
    <div className="mo-shell grid h-[100svh] min-h-0 grid-rows-[auto_minmax(0,1fr)]">
      <a className="mo-skip-link" href="#main-content">
        跳到主要内容
      </a>
      <header className="mo-global-header">
        <NavLink className="mo-brand-link" to={routePaths.welcome()}>
          <MoLockup className="mo-brand-lockup" title="MO" />
        </NavLink>
        <nav aria-label="全局导航">
          <NavLink to={routePaths.agent.list()}>笔记本</NavLink>
          <NavLink to={routePaths.tasks.list()} aria-label="研究任务">
            <span className="mo-nav-long">研究任务</span>
            <span className="mo-nav-short" aria-hidden="true">任务</span>
          </NavLink>
          <NavLink to={routePaths.settings()}>设置</NavLink>
        </nav>
      </header>
      <main
        id="main-content"
        tabIndex={-1}
        className="min-h-0 min-w-0 overflow-x-hidden overflow-y-auto"
      >
        <RouteTransition locationKey={location.key}>
          <Outlet />
        </RouteTransition>
      </main>
    </div>
  )
}
