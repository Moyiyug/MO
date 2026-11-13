import { AlertCircle, ArrowUpRight, FileText, FlaskConical, FolderGit2, MoreVertical, RotateCcw, Trash2 } from 'lucide-react'
import { Link } from 'react-router-dom'

import { getTaskPrimaryRoute } from '@/app/taskPrimaryRoute'
import { TaskStatusBadge } from '@/components/common/StatusBadge'
import { Menu } from '@/components/ui/menu'
import { TASK_STATUS_COPY } from '@/lib/uiCopy'
import type { TaskResponse } from '@/types'

import { LEAD_HUE, taskActivityGroup } from '../taskGroups'
import { shortTaskGoal } from '../taskGoal'
import { TaskGoalDetails } from './TaskGoal'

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

function shortTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const today = new Date()
  if (date.toDateString() === today.toDateString()) {
    return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
  }
  return `${date.getMonth() + 1}月${date.getDate()}日`
}

function repoName(url: string): string {
  return url.replace(/\/+$/, '').split('/').pop() ?? url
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
  const group = taskActivityGroup(task)
  const title = shortTaskGoal(task.goal)
  const nextStep = task.blocking?.kind === 'step_approval'
    ? '处理步骤审批'
    : task.blocking?.kind === 'report_recovery'
      ? '处理报告恢复'
      : statusCopy?.shortHelp ?? '任务状态待确认'
  const repos = task.repo_urls.map(repoName)
  const papers = task.paper_urls?.length ?? 0

  return (
    <li className="m3-task-row m3-fixed-task-record" data-attention={group === 'attention' || undefined}>
      <span className={`m3-lead ${LEAD_HUE[group]}`} aria-hidden="true">
        {group === 'attention' ? <AlertCircle /> : <FlaskConical />}
      </span>
      <div className="m3-li-text">
        <h2 className="m3-fixed-task-record-title">
          <Link to={getTaskPrimaryRoute(task)} className="m3-task-row-link" aria-label={`打开任务 ${title}`}>
            {title}
          </Link>
        </h2>
        <p className="m3-li-sub">
          {repos.length ? (
            <>
              <FolderGit2 aria-hidden />
              <span>{repos.slice(0, 2).join(' · ')}{repos.length > 2 ? ` 等 ${repos.length} 个` : ''}</span>
              <span aria-hidden>·</span>
            </>
          ) : null}
          {papers ? (
            <>
              <FileText aria-hidden />
              <span>{papers} 篇论文</span>
              <span aria-hidden>·</span>
            </>
          ) : null}
          <span className="m3-task-row-help">{nextStep}</span>
        </p>
        <div className="m3-fixed-task-record-meta">
          <TaskStatusBadge status={task.status} />
          <time dateTime={task.updated_at} title={formatDate(task.updated_at)}><span className="sr-only">最近更新 </span>{shortTime(task.updated_at)}</time>
        </div>
        <TaskGoalDetails goal={task.goal} />
      </div>
      <ArrowUpRight className="m3-fixed-task-open-glyph" aria-hidden="true" />
      <div className="m3-task-row-menu">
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
            <button type="button" className="m3-btn m3-btn--icon" aria-label={`任务操作 ${title}`} {...props}>
              <MoreVertical aria-hidden />
            </button>
          )}
        />
      </div>
    </li>
  )
}
