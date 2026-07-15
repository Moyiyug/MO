import { Search } from 'lucide-react'

import { Input } from '@/components/ui/input'
import { TASK_STATUS_COPY } from '@/lib/uiCopy'
import type { TaskStatus } from '@/types'

export type TaskStatusFilter = TaskStatus | 'all'

interface TaskFiltersProps {
  search: string
  status: TaskStatusFilter
  onSearchChange: (value: string) => void
  onStatusChange: (value: TaskStatusFilter) => void
}

export function TaskFilters({
  search,
  status,
  onSearchChange,
  onStatusChange,
}: TaskFiltersProps) {
  return (
    <div className="grid gap-3 border-y border-[var(--mo-line)] py-4 sm:grid-cols-[minmax(0,1fr)_14rem]">
      <label className="relative block">
        <span className="sr-only">搜索任务</span>
        <Search
          className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--mo-ink-muted)]"
          aria-hidden
        />
        <Input
          type="search"
          aria-label="搜索任务"
          value={search}
          onChange={(event) => onSearchChange(event.target.value)}
          placeholder="搜索研究目标或仓库"
          className="pl-9"
        />
      </label>
      <label>
        <span className="sr-only">筛选状态</span>
        <select
          aria-label="筛选状态"
          value={status}
          onChange={(event) => onStatusChange(event.target.value as TaskStatusFilter)}
          className="h-9 w-full border border-input bg-background px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <option value="all">全部状态</option>
          {Object.entries(TASK_STATUS_COPY).map(([value, copy]) => (
            <option key={value} value={value}>
              {copy.label}
            </option>
          ))}
        </select>
      </label>
    </div>
  )
}
