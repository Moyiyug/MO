import { Check, Search } from 'lucide-react'

import { TASK_FILTERS, type TaskStatusFilter } from '../taskGroups'

export type { TaskStatusFilter } from '../taskGroups'

interface TaskFiltersProps {
  search: string
  status: TaskStatusFilter
  counts?: Partial<Record<TaskStatusFilter, number>>
  onSearchChange: (value: string) => void
  onStatusChange: (value: TaskStatusFilter) => void
}

/** B-tasks-list: search pill lives in the top app bar; status is a row of M3 filter chips. */
export function TaskSearch({ search, onSearchChange }: Pick<TaskFiltersProps, 'search' | 'onSearchChange'>) {
  return (
    <label className="m3-search m3-tasks-search">
      <Search aria-hidden />
      <span className="sr-only">搜索任务</span>
      <input
        type="search"
        aria-label="搜索任务"
        value={search}
        onChange={(event) => onSearchChange(event.target.value)}
        placeholder="搜索研究目标或仓库"
      />
    </label>
  )
}

export function TaskFilters({ status, counts, onStatusChange }: Pick<TaskFiltersProps, 'status' | 'counts' | 'onStatusChange'>) {
  return (
    <div className="m3-chips" role="group" aria-label="筛选状态">
      {TASK_FILTERS.filter((filter) => filter.id === 'all' || (counts?.[filter.id] ?? 0) > 0).map((filter) => {
        const on = status === filter.id
        return (
          <button
            key={filter.id}
            type="button"
            className="m3-chip"
            aria-pressed={on}
            onClick={() => onStatusChange(filter.id)}
          >
            {on ? <Check aria-hidden strokeWidth={2.4} /> : null}
            {filter.label}
            {counts?.[filter.id] !== undefined ? <span className="m3-chip-count">{counts[filter.id]}</span> : null}
          </button>
        )
      })}
    </div>
  )
}
