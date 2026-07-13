import { routePaths } from '@/app/routePaths'
import { getTaskPrimaryRoute } from '@/app/taskPrimaryRoute'
import type { TaskResponse } from '@/types/task'

export type TaskStageId =
  | 'plan'
  | 'workflow'
  | 'artifacts'
  | 'evidence'
  | 'comparison'
  | 'report'

export interface TaskStageAvailability {
  artifacts: boolean
  evidence: boolean
  comparison: boolean
  report: boolean
}

export interface TaskStageView {
  id: TaskStageId
  label: string
  href: string
  active: boolean
  available: boolean
  blocked: boolean
}

export const TASK_STAGES = [
  { id: 'plan', label: '计划' },
  { id: 'workflow', label: '工作流' },
  { id: 'artifacts', label: '科研产物' },
  { id: 'evidence', label: '证据' },
  { id: 'comparison', label: '对比' },
  { id: 'report', label: '报告' },
] as const satisfies ReadonlyArray<{ id: TaskStageId; label: string }>

function isStageAvailable(
  id: TaskStageId,
  availability: TaskStageAvailability,
): boolean {
  if (id === 'plan' || id === 'workflow') return true
  return availability[id]
}

export function getTaskStageState(
  task: TaskResponse,
  availability: TaskStageAvailability,
): TaskStageView[] {
  const activeRoute = getTaskPrimaryRoute(task)
  const planBlocked =
    task.status === 'WAITING_USER_CLARIFICATION' ||
    task.status === 'WAITING_USER_APPROVAL'

  return TASK_STAGES.map(({ id, label }) => ({
    id,
    label,
    href: routePaths.tasks.section(task.task_id, id),
    active: routePaths.tasks.section(task.task_id, id) === activeRoute,
    available: isStageAvailable(id, availability),
    blocked: id === 'plan' && planBlocked,
  }))
}
