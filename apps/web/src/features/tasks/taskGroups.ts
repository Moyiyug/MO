import type { TaskResponse, TaskStatus } from '@/types'

/** B-tasks-list filter chips: status groups the user thinks in, not raw backend states. */
export type TaskStatusFilter = 'all' | 'active' | 'attention' | 'draft' | 'done' | 'failed'

export const TASK_FILTERS: Array<{ id: TaskStatusFilter; label: string }> = [
  { id: 'all', label: '全部' },
  { id: 'active', label: '进行中' },
  { id: 'attention', label: '需要处理' },
  { id: 'draft', label: '报告草稿' },
  { id: 'done', label: '已完成' },
  { id: 'failed', label: '失败' },
]

const GROUP: Record<TaskStatus, Exclude<TaskStatusFilter, 'all'>> = {
  CREATED: 'active',
  PLANNING: 'active',
  PLAN_APPROVED: 'active',
  EXECUTING: 'active',
  REPLANNING: 'active',
  WAITING_USER_CLARIFICATION: 'attention',
  WAITING_USER_APPROVAL: 'attention',
  REVIEW_REQUIRED: 'attention',
  REPORT_DRAFT: 'draft',
  DONE: 'done',
  FAILED: 'failed',
}

export function taskGroup(status: TaskStatus): Exclude<TaskStatusFilter, 'all'> {
  return GROUP[status] ?? 'active'
}

export function taskActivityGroup(task: TaskResponse): Exclude<TaskStatusFilter, 'all'> {
  if (task.blocking?.kind === 'step_approval' || task.blocking?.kind === 'report_recovery') return 'attention'
  return taskGroup(task.status)
}

export function matchesFilter(task: TaskResponse, filter: TaskStatusFilter): boolean {
  return filter === 'all' || taskActivityGroup(task) === filter
}

/** 今天 / 本周 / 更早 — list section by last activity. */
export function activityBucket(iso: string, now: number = Date.now()): '今天' | '本周' | '更早' {
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return '更早'
  const start = new Date(now)
  start.setHours(0, 0, 0, 0)
  if (t >= start.getTime()) return '今天'
  if (t >= start.getTime() - 6 * 86_400_000) return '本周'
  return '更早'
}

export const LEAD_HUE: Record<Exclude<TaskStatusFilter, 'all'>, string> = {
  active: 'm3-hue-blue',
  attention: 'm3-hue-amber',
  draft: 'm3-hue-violet',
  done: 'm3-hue-green',
  failed: 'm3-hue-rose',
}
