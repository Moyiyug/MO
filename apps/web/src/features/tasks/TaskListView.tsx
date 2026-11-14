import { Fragment, useMemo, useState } from 'react'
import { MoreVertical, Plus, Trash2, FlaskConical } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { useDeleteAllTasks, useDeleteTask, useRerunTask, useTasks } from '@/api/tasks'
import { QueryState } from '@/components/common/QueryState'
import { StudioPageHeader } from '@/components/common/StudioPageHeader'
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
import { DESTRUCTIVE_CONFIRM_COPY, PAGE_GUIDE_COPY } from '@/lib/uiCopy'
import type { TaskResponse } from '@/types'

import { TaskFilters, TaskSearch, type TaskStatusFilter } from './components/TaskFilters'
import { TaskListItem } from './components/TaskListItem'
import { activityBucket, matchesFilter, taskActivityGroup } from './taskGroups'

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
    } catch {
      toast.error('暂时无法确认是否已重开任务，请刷新列表核对。')
    }
  }

  const handleDelete = async () => {
    if (!deleteTarget) return
    try {
      await deleteTask.mutateAsync(deleteTarget.task_id)
      toast.success('任务已删除')
      setDeleteTarget(null)
    } catch {
      toast.error('暂时无法确认是否已删除任务，请刷新列表核对。')
    }
  }

  const handleDeleteAll = async () => {
    try {
      const result = await deleteAll.mutateAsync()
      toast.success(`已删除 ${result.deleted_task_ids.length} 个任务`)
      setDeleteAllOpen(false)
    } catch {
      toast.error('暂时无法确认批量删除结果，请刷新列表核对。')
    }
  }

  const isEmpty = tasksQuery.data?.length === 0
  const guide = PAGE_GUIDE_COPY.history
  const all = useMemo(() => tasksQuery.data ?? [], [tasksQuery.data])
  const counts = useMemo(() => {
    const next: Partial<Record<TaskStatusFilter, number>> = { all: all.length }
    for (const task of all) {
      const group = taskActivityGroup(task)
      next[group] = (next[group] ?? 0) + 1
    }
    return next
  }, [all])
  return (
    <div className="m3-page mo-tasks-page m3-fixed-task-index min-w-0">
      <StudioPageHeader title="研究任务" eyebrow="让探索有序发生" description="从研究计划到最终报告，专注当前最重要的一步。" emblem={<FlaskConical />} actions={
        <div className="m3-fixed-task-actions">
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
                disabled: !all.length || deleteAll.isPending,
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
      } />

      <section className="m3-fixed-task-library" aria-label="任务列表">
          <div className="m3-fixed-task-toolbar">
            <TaskSearch search={search} onSearchChange={setSearch} />
            <TaskFilters status={status} counts={counts} onStatusChange={setStatus} />
          </div>
          <QueryState
            isLoading={tasksQuery.isLoading}
            isError={tasksQuery.isError}
            error={tasksQuery.error}
            hasData={Boolean(tasksQuery.data)}
            onRetry={() => void tasksQuery.refetch()}
            isEmpty={isEmpty}
            isNoMatch={Boolean(all.length) && tasks.length === 0}
            emptyTitle={all.length ? '没有符合当前筛选条件的任务。' : guide.empty}
            emptyDescription={all.length ? undefined : '创建第一个研究任务后，将在这里按最近活动排序。'}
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
            ) : null}
          </QueryState>
      </section>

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
