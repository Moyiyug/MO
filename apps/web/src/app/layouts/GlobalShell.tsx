import { Compass, FlaskConical, NotebookTabs, Plus, Settings, Wrench } from 'lucide-react'
import { Link, NavLink, Outlet, useLocation, useMatch } from 'react-router-dom'

import { RouteTransition } from '@/components/common/motion/RouteTransition'
import { MoMark } from '@/components/brand/MoLogo'

import { routePaths } from '../routePaths'

/**
 * Design B (Material 3 / NotebookLM, DESIGN-B.md §5–6): an 80px navigation rail
 * (logo · FAB · three destinations) beside the content column. Pages render their own top app bar.
 */
export function GlobalShell() {
  const location = useLocation()
  // the FAB creates whatever the current destination lists: a task on /tasks, otherwise a notebook
  const inTasks = useMatch({ path: '/tasks', end: false })
  const onTaskList = useMatch({ path: '/tasks', end: true })
  const onNotebookList = useMatch({ path: '/agent', end: true })
  const fab = inTasks
    ? { to: routePaths.tasks.new(), label: '新建研究任务' }
    : { to: routePaths.agent.new(), label: '新建笔记本' }

  return (
    <div className="mo-shell m3-shell m3-scope grid h-[100svh] min-h-0 grid-cols-[80px_minmax(0,1fr)]">
      <a className="mo-skip-link" href="#main-content">
        跳到主要内容
      </a>
      <header className="m3-rail">
        <NavLink className="m3-rail-logo mo-brand-link" to={routePaths.welcome()} aria-label="MO">
          <MoMark className="mo-brand-mark" weight="bold" title="" />
        </NavLink>
        <Link to={fab.to} className="m3-rail-fab" data-list-page={onTaskList || onNotebookList ? 'true' : undefined} aria-label={fab.label} data-tip={fab.label} data-tip-side="right">
          <Plus aria-hidden="true" strokeWidth={2} />
        </Link>
        <nav aria-label="全局导航" className="m3-rail-nav mo-global-nav">
          <NavLink to={routePaths.agent.list()} className="m3-rail-item">
            <span className="m3-rail-pill" aria-hidden="true"><NotebookTabs /></span>
            笔记本
          </NavLink>
          <NavLink to={routePaths.proposals()} className="m3-rail-item">
            <span className="m3-rail-pill" aria-hidden="true"><Compass /></span>
            开题
          </NavLink>
          <NavLink to={routePaths.tasks.list()} aria-label="研究任务" className="m3-rail-item">
            <span className="m3-rail-pill" aria-hidden="true"><FlaskConical /></span>
            <span className="mo-nav-long">研究任务</span>
            <span className="mo-nav-short" aria-hidden="true">任务</span>
          </NavLink>
          <NavLink to={routePaths.repro.list()} className="m3-rail-item">
            <span className="m3-rail-pill" aria-hidden="true"><Wrench /></span>
            复现
          </NavLink>
          <NavLink to={routePaths.settings()} className="m3-rail-item">
            <span className="m3-rail-pill" aria-hidden="true"><Settings /></span>
            设置
          </NavLink>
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
