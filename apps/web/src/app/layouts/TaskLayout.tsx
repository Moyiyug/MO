import { ArrowLeft } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, Outlet, useLocation, useParams } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'

import { useProposals } from '@/api/proposals'
import { useTask } from '@/api/tasks'
import { QueryState } from '@/components/common/QueryState'
import { TaskStatusBadge } from '@/components/common/StatusBadge'
import { WorkspaceHeader } from '@/components/common/WorkspaceHeader'
import { TaskGoalDetails } from '@/features/tasks/components/TaskGoal'
import { shortTaskGoal } from '@/features/tasks/taskGoal'
import { TaskStageRail } from '@/features/tasks/components/TaskStageRail'
import { relativeTimeZh } from '@/lib/relativeTime'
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
      hasData={Boolean(task)}
      isEmpty={!taskQuery.isLoading && !taskQuery.isError && !task}
      emptyTitle="未找到任务"
      emptyDescription="这个任务暂时不可用，请返回研究任务列表后重试。"
      onRetry={() => void taskQuery.refetch()}
      loadingTitle="正在加载任务"
      loadingDescription="MO 正在读取任务状态与可用研究资源。"
    >
      {task && (
        <div className="mo-task-workspace m3-task min-w-0">
          <WorkspaceHeader
            className="mo-task-context m3-task-head m3-fixed-task-header"
            title={shortTaskGoal(task.goal)}
            leading={
              <Link to={routePaths.tasks.list()} className="m3-btn m3-btn--icon" aria-label="返回研究任务列表">
                <ArrowLeft aria-hidden="true" />
              </Link>
            }
            description={
              <div className="m3-fixed-task-meta">
                <TaskStatusBadge status={task.status} />
                {taskMeta(task) && <span>{taskMeta(task)}</span>}
                {task.proposal_id && <SourceProposalLink proposalId={task.proposal_id} />}
                <TaskGoalDetails key={task.task_id} goal={task.goal} />
              </div>
            }
            actions={primaryAction && <div className="mo-task-context-actions" role="region" aria-label="任务主操作">{primaryAction}</div>}
          />
          <TaskStageRail
            stages={getTaskStageState(
              task,
              availability ?? getDefaultAvailability(task),
              pathname,
            )}
          />
          <div className="mo-task-frame min-w-0">
            <section className="mo-task-surface min-w-0" aria-label="任务工作区">
              <Outlet context={{ task } satisfies TaskLayoutOutletContext} />
            </section>
          </div>
        </div>
      )}
    </QueryState>
  )
}

function SourceProposalLink({ proposalId }: { proposalId: string }) {
  const proposals = useProposals()
  const source = proposals.data?.find((proposal) => proposal.id === proposalId)
  if (!source) return null
  return (
    <Link className="m3-btn m3-btn--text" to={routePaths.proposal(source.conversation_id)} state={{ returnToPreviousEntry: true }}>
      返回来源开题
    </Link>
  )
}

function taskMeta(task: TaskResponse): string {
  const parts: string[] = []
  const repos = task.repo_urls?.length ?? 0
  const papers = task.paper_urls?.length ?? 0
  if (repos) parts.push(`${repos} 个仓库`)
  if (papers) parts.push(`${papers} 篇论文`)
  const when = relativeTimeZh(task.updated_at)
  if (when) parts.push(`更新于 ${when}`)
  return parts.join(' · ')
}
