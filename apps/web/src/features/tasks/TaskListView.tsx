import { useMemo, useState } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { Link, useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { routePaths } from '@/app/routePaths'
import { useDeleteAllTasks, useDeleteTask, useRerunTask, useTasks } from '@/api/tasks'
import { QueryState } from '@/components/common/QueryState'
import { StatusGuide } from '@/components/common/StatusGuide'
import { Button } from '@/components/ui/button'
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
    <main className="mo-page-shell min-w-0 py-6">
      <StatusGuide
        title={guide.title}
        whatNow={isEmpty ? guide.empty : guide.whatNow}
        primaryAction={{ label: CTA_COPY.create, href: routePaths.tasks.new() }}
        ornament="manuscript"
        ornamentLabel={false}
      />

      <section className="mt-6 border-t-2 border-blue-700 bg-background/80" aria-labelledby="task-index-title">
        <header className="flex flex-col gap-3 py-5 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="font-mono text-xs uppercase text-blue-700">T / RESEARCH INDEX</p>
            <h1 id="task-index-title" className="mt-1 text-2xl font-semibold">研究任务索引</h1>
            <p className="mt-1 text-sm text-[var(--mo-ink-muted)]">
              后端状态决定每个任务的下一入口；最近活动优先显示。
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button asChild variant="outline">
              <Link to={routePaths.tasks.new()}>
                <Plus className="h-4 w-4" aria-hidden />
                新建任务
              </Link>
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={isEmpty || deleteAll.isPending}
              onClick={() => setDeleteAllOpen(true)}
            >
              <Trash2 className="h-4 w-4" aria-hidden />
              删除可删除任务
            </Button>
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
            <ul aria-label="研究任务">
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
            <p className="py-10 text-center text-sm text-[var(--mo-ink-muted)]">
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
    </main>
  )
}
