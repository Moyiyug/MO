import type { CSSProperties } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { routePaths } from '@/app/routePaths'

export type BasisTab = 'evidence' | 'comparison' | 'artifacts'
const BASIS_TABS: { id: BasisTab; label: string }[] = [
  { id: 'artifacts', label: '科研产物' }, { id: 'evidence', label: '证据' }, { id: 'comparison', label: '对比' },
]

export function BasisNavigation({ taskId, active, onSelect }: { taskId: string; active: BasisTab; onSelect?: (tab: BasisTab) => void }) {
  const location = useLocation()
  const aggregated = location.pathname.endsWith('/basis')
  return <nav aria-label="依据分类" className="m3-basis-navigation" style={{ '--m3-basis-index': BASIS_TABS.findIndex((item) => item.id === active) } as CSSProperties}>
    <span className="m3-basis-indicator" aria-hidden />
    {BASIS_TABS.map((item) => {
      const params = new URLSearchParams(location.search)
      if (aggregated) params.set('tab', item.id)
      else params.delete('tab')
      return <Link key={item.id} aria-current={item.id === active ? 'page' : undefined} to={`${routePaths.tasks.section(taskId, aggregated ? 'basis' : item.id)}?${params}`} onClick={() => onSelect?.(item.id)}>{item.label}</Link>
    })}
  </nav>
}
