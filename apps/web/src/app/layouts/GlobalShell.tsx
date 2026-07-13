import { NavLink, Outlet } from 'react-router-dom'
import { routePaths } from '../routePaths'

export function GlobalShell() {
  return (
    <div className="mo-shell">
      <a className="mo-skip-link" href="#main-content">
        跳到主要内容
      </a>
      <header className="mo-global-header">
        <NavLink className="mo-brand-link" to={routePaths.welcome()}>
          MO
        </NavLink>
        <nav aria-label="全局导航">
          <NavLink to={routePaths.agent.new()}>Agent</NavLink>
          <NavLink to={routePaths.tasks.list()}>研究任务</NavLink>
          <NavLink to={routePaths.settings()}>设置</NavLink>
        </nav>
      </header>
      <main id="main-content">
        <Outlet />
      </main>
    </div>
  )
}
