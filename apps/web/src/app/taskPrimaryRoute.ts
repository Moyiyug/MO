import type { TaskResponse } from '@/types/task'

import { routePaths } from './routePaths'

export function getTaskPrimaryRoute(task: TaskResponse): string {
  // Report recovery is decided on the workflow page. This status otherwise
  // means the plan is waiting, and the task list would hide that page.
  if (task.blocking?.kind === 'report_recovery') {
    return routePaths.tasks.section(task.task_id, 'workflow')
  }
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
