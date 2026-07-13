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

export type TaskStageProgress =
  | 'completed'
  | 'current'
  | 'upcoming'
  | 'unavailable'

export interface TaskStageView {
  id: TaskStageId
  label: string
  href: string
  active: boolean
  available: boolean
  blocked: boolean
  progress: TaskStageProgress
}

export const TASK_STAGES = [
  { id: 'plan', label: '计划' },
  { id: 'workflow', label: '工作流' },
  { id: 'artifacts', label: '科研产物' },
  { id: 'evidence', label: '证据' },
  { id: 'comparison', label: '对比' },
  { id: 'report', label: '报告' },
] as const satisfies ReadonlyArray<{ id: TaskStageId; label: string }>

function isResourceAvailable(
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
  const activeIndex = TASK_STAGES.findIndex(
    ({ id }) => routePaths.tasks.section(task.task_id, id) === activeRoute,
  )
  const planBlocked =
    task.status === 'WAITING_USER_CLARIFICATION' ||
    task.status === 'WAITING_USER_APPROVAL'

  return TASK_STAGES.map(({ id, label }, index) => {
    const href = routePaths.tasks.section(task.task_id, id)
    const resourceAvailable = isResourceAvailable(id, availability)
    const gatedByPlan = activeIndex === 0 && index > activeIndex
    const available = resourceAvailable && !gatedByPlan
    const progress: TaskStageProgress =
      index === activeIndex
        ? 'current'
        : !resourceAvailable
          ? 'unavailable'
          : index < activeIndex
            ? 'completed'
            : 'upcoming'

    return {
      id,
      label,
      href,
      active: progress === 'current',
      available,
      blocked: id === 'plan' && planBlocked,
      progress,
    }
  })
}
