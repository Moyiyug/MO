import { Plus } from 'lucide-react'
import { useLayoutEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useMatch } from 'react-router-dom'

import { RouteTransition } from '@/components/common/motion/RouteTransition'
import { MoMark } from '@/components/brand/MoLogo'

import { routePaths } from '../routePaths'
import { HeaderSlotContext } from './headerSlotContext'

/**
 * One 64px top bar (AUDIT A1/A2): O-graph mark · page slot (notebook title) · text nav with a sliding pill · primary action.
 */
export function GlobalShell() {
  const location = useLocation()
  // the list page owns the one 新建笔记本 CTA (AUDIT G1); inside a notebook the header belongs to the notebook
  const inNotebooks = useMatch({ path: '/agent', end: true })
  const [slot, setSlot] = useState<HTMLDivElement | null>(null)
  const nav = useRef<HTMLElement>(null)
  const [pill, setPill] = useState<{ left: number; width: number } | null>(null)

  useLayoutEffect(() => {
    const active = nav.current?.querySelector<HTMLAnchorElement>('a[aria-current="page"], a.active')
    setPill(active ? { left: active.offsetLeft, width: active.offsetWidth } : null)
  }, [location.key])

  return (
    <div className="mo-shell grid h-[100svh] min-h-0 grid-rows-[auto_minmax(0,1fr)]">
      <a className="mo-skip-link" href="#main-content">
        跳到主要内容
      </a>
      <header className="mo-global-header">
        <NavLink className="mo-brand-link" to={routePaths.welcome()} aria-label="MO">
          <MoMark className="mo-brand-mark" weight="bold" title="" />
        </NavLink>
        <div ref={setSlot} className="mo-header-slot" />
        <nav ref={nav} aria-label="全局导航" className="mo-global-nav">
          {pill ? <span className="mo-nav-pill" aria-hidden="true" style={{ transform: `translateX(${pill.left}px)`, width: pill.width }} /> : null}
          <NavLink to={routePaths.agent.list()}>笔记本</NavLink>
          <NavLink to={routePaths.tasks.list()} aria-label="研究任务">
            <span className="mo-nav-long">研究任务</span>
            <span className="mo-nav-short" aria-hidden="true">任务</span>
          </NavLink>
          <NavLink to={routePaths.settings()}>设置</NavLink>
        </nav>
        {inNotebooks ? (
          <Link to={routePaths.agent.new()} className="ui-btn ui-btn--primary mo-header-cta">
            <Plus aria-hidden="true" />
            <span className="mo-nav-long">新建笔记本</span>
          </Link>
        ) : null}
      </header>
      <main
        id="main-content"
        tabIndex={-1}
        className="min-h-0 min-w-0 overflow-x-hidden overflow-y-auto"
      >
        <HeaderSlotContext.Provider value={slot}>
          <RouteTransition locationKey={location.key}>
            <Outlet />
          </RouteTransition>
        </HeaderSlotContext.Provider>
      </main>
    </div>
  )
}
