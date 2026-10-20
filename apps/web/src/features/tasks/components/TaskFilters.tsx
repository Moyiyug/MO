import { ChevronDown, Search } from 'lucide-react'

import { TASK_STATUS_COPY } from '@/lib/uiCopy'
import type { TaskStatus } from '@/types'

export type TaskStatusFilter = TaskStatus | 'all'

interface TaskFiltersProps {
  search: string
  status: TaskStatusFilter
  onSearchChange: (value: string) => void
  onStatusChange: (value: TaskStatusFilter) => void
}

/** AUDIT G1/G2 filter bar: one 36px pill height for search and status. */
export function TaskFilters({
  search,
  status,
  onSearchChange,
  onStatusChange,
}: TaskFiltersProps) {
  return (
    <div className="mo-filterbar">
      <label className="mo-filter-search">
        <span className="sr-only">搜索任务</span>
        <Search aria-hidden />
        <input
          type="search"
          aria-label="搜索任务"
          value={search}
          onChange={(event) => onSearchChange(event.target.value)}
          placeholder="搜索研究目标或仓库"
        />
      </label>
      <label className="mo-filter-select">
        <span className="sr-only">筛选状态</span>
        <select
          aria-label="筛选状态"
          value={status}
          onChange={(event) => onStatusChange(event.target.value as TaskStatusFilter)}
        >
          <option value="all">全部状态</option>
          {Object.entries(TASK_STATUS_COPY).map(([value, copy]) => (
            <option key={value} value={value}>
              {copy.label}
            </option>
          ))}
        </select>
        <ChevronDown aria-hidden />
      </label>
    </div>
  )
}
