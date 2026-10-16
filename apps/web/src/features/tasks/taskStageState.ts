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
  /** 导航高亮位：当前正在查看的阶段，不等同于任务当前阶段。 */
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
  currentPathname?: string,
): TaskStageView[] {
  const activeRoute = getTaskPrimaryRoute(task)
  const activeIndex = TASK_STAGES.findIndex(
    ({ id }) => routePaths.tasks.section(task.task_id, id) === activeRoute,
  )
  const planBlocked =
    task.blocking?.kind !== 'report_recovery' &&
    (task.status === 'WAITING_USER_CLARIFICATION' ||
      task.status === 'WAITING_USER_APPROVAL')
  // 导航高亮跟随当前 URL（含 report/:sectionKey 这类子路由），未命中时回落到
  // 任务当前阶段，保证阶段栏始终有一个"你在哪"的落点。
  const viewedIndex = currentPathname
    ? TASK_STAGES.findIndex(({ id }) => {
        const href = routePaths.tasks.section(task.task_id, id)
        return currentPathname === href || currentPathname.startsWith(`${href}/`)
      })
    : -1
  const highlightedIndex = viewedIndex >= 0 ? viewedIndex : activeIndex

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
      // active 表示"当前查看的阶段"（导航高亮），progress 表示任务真实进度；
      // 两者不再互相推导，因此完成后仍能看出任务当前阶段在哪一节。
      active: index === highlightedIndex,
      available,
      blocked: id === 'plan' && planBlocked,
      progress,
    }
  })
}
