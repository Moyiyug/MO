import { Fragment, useMemo, useState } from 'react'
import { MoreVertical, Plus, Trash2 } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { useDeleteAllTasks, useDeleteTask, useRerunTask, useTasks } from '@/api/tasks'
import { QueryState } from '@/components/common/QueryState'
import { Button } from '@/components/ui/button'
import { Menu } from '@/components/ui/menu'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { CTA_COPY, DESTRUCTIVE_CONFIRM_COPY, PAGE_GUIDE_COPY, TASK_STATUS_COPY } from '@/lib/uiCopy'
import type { TaskResponse } from '@/types'

import { getTaskPrimaryRoute } from '@/app/taskPrimaryRoute'

import { TaskFilters, TaskSearch, type TaskStatusFilter } from './components/TaskFilters'
import { TaskListItem } from './components/TaskListItem'
import { activityBucket, matchesFilter, taskGroup } from './taskGroups'

function matchesTask(task: TaskResponse, search: string, status: TaskStatusFilter): boolean {
  const normalized = search.trim().toLocaleLowerCase()
  const matchesSearch =
    normalized.length === 0 ||
    task.goal.toLocaleLowerCase().includes(normalized) ||
    task.repo_urls.some((repo) => repo.toLocaleLowerCase().includes(normalized))
  return matchesSearch && matchesFilter(task, status)
}

export function TaskListView() {
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState<TaskStatusFilter>('all')
  const [deleteTarget, setDeleteTarget] = useState<TaskResponse | null>(null)
  const [deleteAllOpen, setDeleteAllOpen] = useState(false)
  const tasksQuery = useTasks()
  const rerun = useRerunTask()
  const deleteTask = useDeleteTask()
  const deleteAll = useDeleteAllTasks()

  const tasks = useMemo(
    () =>
      [...(tasksQuery.data ?? [])]
        .sort((left, right) => Date.parse(right.updated_at) - Date.parse(left.updated_at))
        .filter((task) => matchesTask(task, search, status)),
    [search, status, tasksQuery.data],
  )

  const handleRerun = async (taskId: string) => {
    try {
      const created = await rerun.mutateAsync(taskId)
      toast.success('已创建新的计划任务')
      navigate(routePaths.tasks.section(created.task_id, 'plan'))
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '重开任务失败')
    }
  }

  const handleDelete = async () => {
    if (!deleteTarget) return
    try {
      await deleteTask.mutateAsync(deleteTarget.task_id)
      toast.success('任务已删除')
      setDeleteTarget(null)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '删除任务失败')
    }
  }

  const handleDeleteAll = async () => {
    try {
      const result = await deleteAll.mutateAsync()
      toast.success(`已删除 ${result.deleted_task_ids.length} 个任务`)
      setDeleteAllOpen(false)
    } catch (error) {
      toast.error(error instanceof Error ? error.message : '批量删除失败')
    }
  }

  const isEmpty = (tasksQuery.data?.length ?? 0) === 0
  const guide = PAGE_GUIDE_COPY.history
  const all = useMemo(() => tasksQuery.data ?? [], [tasksQuery.data])
  const counts = useMemo(() => {
    const next: Partial<Record<TaskStatusFilter, number>> = { all: all.length }
    for (const task of all) {
      const group = taskGroup(task.status)
      next[group] = (next[group] ?? 0) + 1
    }
    return next
  }, [all])
  const attention = useMemo(
    () => [...all].sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at)).find((task) => taskGroup(task.status) === 'attention'),
    [all],
  )

  return (
    <div className="m3-page mo-tasks-page min-w-0">
      <header className="m3-topbar m3-tasks-bar">
        <h1 id="task-index-title" className="m3-tasks-title">研究任务</h1>
        <TaskSearch search={search} onSearchChange={setSearch} />
        <div className="m3-topbar-actions">
          <Link to={routePaths.tasks.new()} className="m3-btn m3-btn--filled">
            <Plus aria-hidden />
            新建研究任务
          </Link>
          <Menu
            label="任务列表操作"
            items={[
              {
                key: 'delete-all',
                label: '删除可删除任务',
                icon: <Trash2 aria-hidden />,
                danger: true,
                disabled: isEmpty || deleteAll.isPending,
                onSelect: () => setDeleteAllOpen(true),
              },
            ]}
            trigger={(props) => (
              <button type="button" className="m3-btn m3-btn--icon" aria-label="更多任务操作" {...props}>
                <MoreVertical aria-hidden />
              </button>
            )}
          />
        </div>
      </header>

      <div className="m3-page-body m3-grid-2 m3-grid-2--320">
        <section className="m3-panel m3-tasks-main" aria-labelledby="task-index-title">
          <div className="m3-tasks-filters">
            <TaskFilters status={status} counts={counts} onStatusChange={setStatus} />
            <span className="m3-tasks-sort">最近活动优先</span>
          </div>
          <QueryState
            isLoading={tasksQuery.isLoading}
            isError={tasksQuery.isError}
            error={tasksQuery.error}
            onRetry={() => void tasksQuery.refetch()}
            isEmpty={isEmpty}
            emptyTitle={guide.empty}
            emptyDescription="创建第一个研究任务后，将在这里按最近活动排序。"
            emptyAction={{ label: CTA_COPY.create, href: routePaths.tasks.new() }}
          >
            {tasks.length > 0 ? (
              <ul aria-label="研究任务" className="m3-task-list">
                {tasks.map((task, index) => {
                  const bucket = activityBucket(task.updated_at)
                  const showHead = index === 0 || activityBucket(tasks[index - 1].updated_at) !== bucket
                  return (
                    <Fragment key={task.task_id}>
                      {showHead ? <li role="presentation" className="m3-list-group">{bucket}</li> : null}
                      <TaskListItem
                        task={task}
                        isRerunning={rerun.isPending}
                        isDeleting={deleteTask.isPending && deleteTarget?.task_id === task.task_id}
                        onRerun={(taskId) => void handleRerun(taskId)}
                        onDelete={setDeleteTarget}
                      />
                    </Fragment>
                  )
                })}
              </ul>
            ) : !isEmpty ? (
              <p className="mo-empty-line m3-empty-line">
                没有符合当前筛选条件的任务。
              </p>
            ) : null}
          </QueryState>
        </section>

        <aside className="m3-panel m3-tasks-side m3-sticky-side" aria-label="任务概览">
          <h2 className="m3-side-title">概览</h2>
          <div className="m3-kv">
            <button type="button" className="m3-stat m3-stat--primary" onClick={() => setStatus('all')}><b>{counts.all ?? 0}</b><small>全部任务</small></button>
            <button type="button" className="m3-stat" onClick={() => setStatus('active')}><b>{counts.active ?? 0}</b><small>进行中</small></button>
            <button type="button" className="m3-stat" onClick={() => setStatus('draft')}><b>{counts.draft ?? 0}</b><small>报告草稿</small></button>
            <button type="button" className="m3-stat" onClick={() => setStatus('done')}><b>{counts.done ?? 0}</b><small>已完成</small></button>
          </div>
          {attention ? (
            <>
              <h2 className="m3-side-title">需要你处理</h2>
              <div className="m3-attention">
                <b title={attention.goal}>{attention.goal}</b>
                <small>{TASK_STATUS_COPY[attention.status]?.shortHelp ?? '等你确认后才会继续'}</small>
                <Link to={getTaskPrimaryRoute(attention)} className="m3-btn m3-btn--tonal m3-btn--sm m3-attention-btn">去处理</Link>
              </div>
            </>
          ) : null}
          <p className="m3-side-note">任务按最近活动排序。点开一行进入它的下一步：计划未确认进计划页，执行中进进度页，有报告进报告页。</p>
        </aside>
      </div>

      <Dialog open={Boolean(deleteTarget)} onOpenChange={(open) => !open && setDeleteTarget(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{DESTRUCTIVE_CONFIRM_COPY.deleteTask.title}</DialogTitle>
            <DialogDescription>{DESTRUCTIVE_CONFIRM_COPY.deleteTask.description}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteTarget(null)}>取消</Button>
            <Button variant="destructive" disabled={deleteTask.isPending} onClick={() => void handleDelete()}>
              {DESTRUCTIVE_CONFIRM_COPY.deleteTask.confirmLabel}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={deleteAllOpen} onOpenChange={setDeleteAllOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>删除所有可删除任务</DialogTitle>
            <DialogDescription>执行中的任务会保留；其余任务及本地任务数据将被删除。</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDeleteAllOpen(false)}>取消</Button>
            <Button variant="destructive" disabled={deleteAll.isPending} onClick={() => void handleDeleteAll()}>
              确认删除
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}
