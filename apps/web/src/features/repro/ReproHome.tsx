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
      <nav aria-label="复现工作台视图" className="repro-home-nav m3-chips">
        <Link to={routePaths.repro.list()} aria-current={history ? undefined : 'page'} className="m3-chip"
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
          }}>新建复现</Link>
        <Link to={position?.href ?? reproHistoryHref()} state={{ reproHistoryPrevious: position?.previous }}
          aria-current={history ? 'page' : undefined} className="m3-chip">历史记录</Link>
      </nav>
      {history ? <ReproHistory key={search} /> : <ReproPrepareForm />}
    </div>
  )
}
