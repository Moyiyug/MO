import { ChevronRight, MoreVertical, RotateCcw, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'

import { getTaskPrimaryRoute } from '@/app/taskPrimaryRoute'
import { TaskStatusBadge } from '@/components/common/StatusBadge'
import { Menu } from '@/components/ui/menu'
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

/** AUDIT G2: the whole row opens the task; the only trailing control is ⋮ (重开 / 删除). */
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
    <li className="mo-task-row">
      <div className="mo-task-row-main">
        <div className="mo-task-row-top">
          <TaskStatusBadge status={task.status} />
          <span className="mo-task-row-meta">
            {task.output_language === 'en' ? 'EN' : '中文'} · {task.repo_urls.length} 个仓库
          </span>
        </div>
        <h2 className="mo-task-title" title={task.goal}>
          <Link to={getTaskPrimaryRoute(task)} className="mo-task-row-link" aria-label={`打开任务 ${task.goal}`}>
            {task.goal}
          </Link>
        </h2>
        <p className="mo-task-row-help">{statusCopy?.shortHelp ?? '任务状态待确认'}</p>
        <p className="mo-task-row-meta">
          <span>最近活动 {formatDate(task.updated_at)}</span>
          <span>创建于 {formatDate(task.created_at)}</span>
        </p>
      </div>
      <div className="mo-task-row-tail">
        <Menu
          label="任务操作"
          items={[
            { key: 'rerun', label: '重开任务', icon: <RotateCcw aria-hidden />, disabled: isRerunning, title: '基于当前输入创建新的计划任务', onSelect: () => onRerun(task.task_id) },
            {
              key: 'delete',
              label: '删除任务',
              icon: <Trash2 aria-hidden />,
              danger: true,
              disabled: isExecuting || isDeleting,
              title: isExecuting ? '执行中的任务暂不可删除' : undefined,
              onSelect: () => onDelete(task),
            },
          ]}
          trigger={(props) => (
            <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label={`任务操作 ${task.goal}`} {...props}>
              <MoreVertical aria-hidden />
            </button>
          )}
        />
        <ChevronRight className="mo-task-row-chevron" aria-hidden />
      </div>
    </li>
  )
}
