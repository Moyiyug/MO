import { History, Plus } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'

import { WorkspaceHeader } from '@/components/common/WorkspaceHeader'
import { routePaths } from '@/app/routePaths'

import { ReproHistory } from './ReproHistory'
import { ReproPrepareForm } from './ReproPrepareForm'
import { reproHistoryHref, useReproHistoryPosition } from './reproHistoryNavigation'

export function ReproHome() {
  const { search, hash, state } = useLocation()
  const position = useReproHistoryPosition()
  const history = hash !== '#repro-url' && new URLSearchParams(search).get('view') === 'history'
  return (
    <div className="repro-page" data-testid="repro-home">
      <WorkspaceHeader title="复现工作台" />
      <p className="repro-home-description">确认来源与目标，再生成待审阅计划。</p>
      <nav aria-label="复现工作台视图" className="repro-home-nav" data-view={history ? 'history' : 'new'}>
        <span className="repro-home-nav-indicator" aria-hidden="true" />
        <Link to={routePaths.repro.list()} aria-current={history ? undefined : 'page'}
          onClick={(event) => {
            if (!history) return
            const href = `${routePaths.repro.list()}${search}`
            const saved = position?.href === href ? position : undefined
            useReproHistoryPosition.setState({
              href,
              scroll: event.currentTarget.closest('main')?.scrollTop ?? 0,
              selected: saved?.selected,
              previous: state?.reproHistoryPrevious ?? saved?.previous ?? [],
            }, true)
          }}><Plus size={16} aria-hidden="true" />新建复现</Link>
        <Link to={position?.href ?? reproHistoryHref()} state={{ reproHistoryPrevious: position?.previous }}
          aria-current={history ? 'page' : undefined}><History size={16} aria-hidden="true" />历史记录</Link>
      </nav>
      {history ? <ReproHistory key={search} /> : <ReproPrepareForm />}
    </div>
  )
}
