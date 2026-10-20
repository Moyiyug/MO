import { useMemo, useState } from 'react'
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
import { CTA_COPY, DESTRUCTIVE_CONFIRM_COPY, PAGE_GUIDE_COPY } from '@/lib/uiCopy'
import type { TaskResponse } from '@/types'

import { TaskFilters, type TaskStatusFilter } from './components/TaskFilters'
import { TaskListItem } from './components/TaskListItem'

function matchesTask(task: TaskResponse, search: string, status: TaskStatusFilter): boolean {
  const normalized = search.trim().toLocaleLowerCase()
  const matchesSearch =
    normalized.length === 0 ||
    task.goal.toLocaleLowerCase().includes(normalized) ||
    task.repo_urls.some((repo) => repo.toLocaleLowerCase().includes(normalized))
  return matchesSearch && (status === 'all' || task.status === status)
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

  return (
    <div className="mo-page-shell mo-tasks-page min-w-0 py-6">
      <section aria-labelledby="task-index-title">
        <header className="mo-page-head">
          <div className="min-w-0">
            <h1 id="task-index-title">研究任务</h1>
            <p>{isEmpty ? guide.empty : '最近活动优先；点一行进入它的下一步。'}</p>
          </div>
          <div className="mo-page-head-actions">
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
                <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon-md" aria-label="更多任务操作" {...props}>
                  <MoreVertical aria-hidden />
                </button>
              )}
            />
            <Link to={routePaths.tasks.new()} className="ui-btn ui-btn--primary">
              <Plus aria-hidden />
              新建任务
            </Link>
          </div>
        </header>

        <TaskFilters
          search={search}
          status={status}
          onSearchChange={setSearch}
          onStatusChange={setStatus}
        />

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
            <ul aria-label="研究任务" className="mo-task-list">
              {tasks.map((task) => (
                <TaskListItem
                  key={task.task_id}
                  task={task}
                  isRerunning={rerun.isPending}
                  isDeleting={deleteTask.isPending && deleteTarget?.task_id === task.task_id}
                  onRerun={(taskId) => void handleRerun(taskId)}
                  onDelete={setDeleteTarget}
                />
              ))}
            </ul>
          ) : !isEmpty ? (
            <p className="mo-empty-line">
              没有符合当前筛选条件的任务。
            </p>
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
