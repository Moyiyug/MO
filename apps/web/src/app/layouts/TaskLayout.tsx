import type { ReactNode } from 'react'
import { Outlet, useLocation, useParams } from 'react-router-dom'

import { useTask } from '@/api/tasks'
import { QueryState } from '@/components/common/QueryState'
import { TaskStatusBadge } from '@/components/common/StatusBadge'
import { TaskStageRail } from '@/features/tasks/components/TaskStageRail'
import {
  getTaskStageState,
  type TaskStageAvailability,
} from '@/features/tasks/taskStageState'
import type { TaskResponse } from '@/types/task'

interface TaskLayoutProps {
  availability?: TaskStageAvailability
  primaryAction?: ReactNode
}

export interface TaskLayoutOutletContext {
  task: TaskResponse
}

function getDefaultAvailability(task: TaskResponse): TaskStageAvailability {
  const reportAvailable =
    task.status === 'REPORT_DRAFT' ||
    task.status === 'REVIEW_REQUIRED' ||
    task.status === 'DONE'

  return {
    artifacts: reportAvailable,
    evidence: reportAvailable,
    comparison: reportAvailable,
    report: reportAvailable,
  }
}

export function TaskLayout({ availability, primaryAction }: TaskLayoutProps) {
  const { taskId } = useParams<{ taskId: string }>()
  const { pathname } = useLocation()
  const taskQuery = useTask(taskId)
  const task = taskQuery.data

  return (
    <QueryState
      isLoading={taskQuery.isLoading}
      isError={taskQuery.isError}
      error={taskQuery.error}
      isEmpty={!taskQuery.isLoading && !taskQuery.isError && !task}
      emptyTitle="未找到任务"
      emptyDescription="这个任务暂时不可用，请返回研究任务列表后重试。"
      onRetry={() => void taskQuery.refetch()}
      loadingTitle="正在加载任务"
      loadingDescription="MO 正在读取任务状态与可用研究资源。"
    >
      {task && (
        <div className="mo-task-workspace min-w-0">
          <header className="mo-task-context sticky top-0 z-30 flex min-w-0 flex-wrap items-center justify-between gap-3 px-4 py-3">
            <span className="mo-task-context-plane" aria-hidden="true" />
            <div className="mo-task-context-copy min-w-0 flex-1">
              <p className="mo-task-context-kicker">TASK / RESEARCH FIELD</p>
              <h1 className="mo-task-context-title break-words text-lg font-semibold" title={task.goal}>
                {task.goal}
              </h1>
            </div>
            <div className="mo-task-context-actions flex min-w-0 flex-wrap items-center justify-end gap-3">
              <TaskStatusBadge status={task.status} />
              {primaryAction && (
                <div role="region" aria-label="任务主操作">
                  {primaryAction}
                </div>
              )}
            </div>
          </header>

          <div className="mo-task-frame grid min-w-0 grid-cols-1 gap-4 px-4 py-4 lg:grid-cols-[13rem_minmax(0,1fr)]">
            <TaskStageRail
              stages={getTaskStageState(
                task,
                availability ?? getDefaultAvailability(task),
                pathname,
              )}
            />
            <section className="mo-task-surface min-w-0" aria-label="任务工作区">
              <Outlet context={{ task } satisfies TaskLayoutOutletContext} />
            </section>
          </div>
        </div>
      )}
    </QueryState>
  )
}
