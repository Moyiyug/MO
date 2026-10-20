import { Clock3, ExternalLink, RotateCcw, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'

import { getTaskPrimaryRoute } from '@/app/taskPrimaryRoute'
import { TaskStatusBadge } from '@/components/common/StatusBadge'
import { Button } from '@/components/ui/button'
import { TASK_STATUS_COPY } from '@/lib/uiCopy'
import type { TaskResponse } from '@/types'

interface TaskListItemProps {
  task: TaskResponse
  isRerunning: boolean
  isDeleting: boolean
  onRerun: (taskId: string) => void
  onDelete: (task: TaskResponse) => void
}

function formatDate(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString('zh-CN', { dateStyle: 'medium', timeStyle: 'short' })
}

export function TaskListItem({
  task,
  isRerunning,
  isDeleting,
  onRerun,
  onDelete,
}: TaskListItemProps) {
  const isExecuting = task.status === 'EXECUTING'
  const statusCopy = TASK_STATUS_COPY[task.status]

  return (
    <li className="group border-b border-[var(--mo-line)] py-5 last:border-b-0">
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_auto] lg:items-start">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <TaskStatusBadge status={task.status} />
            <span className="font-mono text-xs text-[var(--mo-ink-muted)]">
              {task.output_language === 'en' ? 'EN' : 'ZH'} / {task.repo_urls.length} repos
            </span>
          </div>
          <h2 className="mo-task-title mt-3 break-words text-lg font-semibold text-[var(--mo-ink)]" title={task.goal}>
            {task.goal}
          </h2>
          <p className="mt-2 text-sm text-[var(--mo-ink-muted)]">
            {statusCopy?.shortHelp ?? '任务状态待确认'}
          </p>
          <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-[var(--mo-ink-muted)]">
            <span className="inline-flex items-center gap-1.5">
              <Clock3 className="h-3.5 w-3.5" aria-hidden />
              最近活动 {formatDate(task.updated_at)}
            </span>
            <span>创建于 {formatDate(task.created_at)}</span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 lg:justify-end">
          <Button asChild size="sm">
            <Link to={getTaskPrimaryRoute(task)} aria-label="打开任务">
              <ExternalLink className="h-4 w-4" aria-hidden />
              打开
            </Link>
          </Button>
          <Button
            type="button"
            size="icon"
            variant="outline"
            aria-label="重开任务"
            title="基于当前输入创建新的计划任务"
            disabled={isRerunning}
            onClick={() => onRerun(task.task_id)}
          >
            <RotateCcw className="h-4 w-4" aria-hidden />
          </Button>
          <Button
            type="button"
            size="icon"
            variant="outline"
            aria-label="删除任务"
            title={isExecuting ? '执行中的任务暂不可删除' : '删除任务'}
            disabled={isExecuting || isDeleting}
            onClick={() => onDelete(task)}
          >
            <Trash2 className="h-4 w-4" aria-hidden />
          </Button>
        </div>
      </div>
    </li>
  )
}
