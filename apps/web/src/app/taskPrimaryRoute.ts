import type { TaskResponse } from '@/types/task'

import { routePaths } from './routePaths'

export function getTaskPrimaryRoute(task: TaskResponse): string {
  switch (task.status) {
    case 'CREATED':
    case 'PLANNING':
    case 'WAITING_USER_CLARIFICATION':
    case 'WAITING_USER_APPROVAL':
    case 'REPLANNING':
      return routePaths.tasks.section(task.task_id, 'plan')
    case 'PLAN_APPROVED':
    case 'EXECUTING':
    case 'FAILED':
      return routePaths.tasks.section(task.task_id, 'workflow')
    case 'REPORT_DRAFT':
    case 'REVIEW_REQUIRED':
    case 'DONE':
      return routePaths.tasks.section(task.task_id, 'report')
  }
}
