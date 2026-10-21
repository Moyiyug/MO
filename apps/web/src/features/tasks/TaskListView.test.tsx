import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  useDeleteAllTasks,
  useDeleteTask,
  useRerunTask,
  useTasks,
} from '@/api/tasks'
import type { TaskResponse } from '@/types'

import { TaskListView } from './TaskListView'

vi.mock('@/api/tasks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/tasks')>()
  return {
    ...actual,
    useTasks: vi.fn(),
    useRerunTask: vi.fn(),
    useDeleteTask: vi.fn(),
    useDeleteAllTasks: vi.fn(),
  }
})

const baseTask: TaskResponse = {
  task_id: 'task-1',
  goal: '比较 RAG 框架',
  status: 'WAITING_USER_APPROVAL',
  repo_urls: [],
  paper_urls: [],
  output_language: 'zh',
  template: null,
  permissions: {
    allow_web_search: false,
    allow_repo_clone: true,
    allow_smoke_test: false,
    allow_dependency_install: false,
    has_gpu: false,
    max_runtime_minutes: 30,
  },
  created_at: '2026-07-14T00:00:00Z',
  updated_at: '2026-07-14T01:00:00Z',
}

const tasks: TaskResponse[] = [
  baseTask,
  {
    ...baseTask,
    task_id: 'task-2',
    goal: '评估 Agent 框架',
    status: 'EXECUTING',
    created_at: '2026-07-13T00:00:00Z',
    updated_at: '2026-07-14T03:00:00Z',
  },
  {
    ...baseTask,
    task_id: 'task-3',
    goal: '复核报告证据',
    status: 'DONE',
    updated_at: '2026-07-14T02:00:00Z',
  },
]

const rerun = vi.fn()
const remove = vi.fn()

function LocationProbe() {
  return <output data-testid="location">{useLocation().pathname}</output>
}

function renderView() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/tasks']}>
        <TaskListView />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('TaskListView', () => {
  beforeEach(() => {
    rerun.mockReset()
    remove.mockReset()
    vi.mocked(useTasks).mockReturnValue({
      data: tasks,
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never)
    vi.mocked(useRerunTask).mockReturnValue({ mutateAsync: rerun, isPending: false } as never)
    vi.mocked(useDeleteTask).mockReturnValue({ mutateAsync: remove, isPending: false } as never)
    vi.mocked(useDeleteAllTasks).mockReturnValue({ mutateAsync: vi.fn(), isPending: false } as never)
  })

  it('orders by latest activity and opens each task through its canonical route', () => {
    renderView()
    const rows = screen.getAllByRole('listitem')
    expect(within(rows[0]).getByText('评估 Agent 框架')).toBeInTheDocument()
    expect(within(rows[1]).getByText('复核报告证据')).toBeInTheDocument()
    expect(within(rows[2]).getByText('比较 RAG 框架')).toBeInTheDocument()
    expect(within(rows[0]).getByRole('link', { name: /^打开任务/ })).toHaveAttribute(
      'href',
      '/tasks/task-2/workflow',
    )
    expect(within(rows[1]).getByRole('link', { name: /^打开任务/ })).toHaveAttribute(
      'href',
      '/tasks/task-3/report',
    )
  })

  it('combines text search and status filtering without hiding task state', async () => {
    renderView()
    await userEvent.type(screen.getByRole('searchbox', { name: '搜索任务' }), '报告')
    const list = screen.getByRole('list', { name: '研究任务' })
    expect(within(list).getByText('复核报告证据')).toBeInTheDocument()
    // the side “需要你处理” card is global and intentionally not filtered by search
    expect(within(list).queryByText('比较 RAG 框架')).not.toBeInTheDocument()

    await userEvent.clear(screen.getByRole('searchbox', { name: '搜索任务' }))
    await userEvent.click(within(screen.getByRole('group', { name: '筛选状态' })).getByRole('button', { name: /^进行中/ }))
    expect(screen.getByText('评估 Agent 框架')).toBeInTheDocument()
    expect(screen.queryByText('复核报告证据')).not.toBeInTheDocument()
    expect(screen.getByLabelText('任务状态：执行中')).toBeInTheDocument()
  })

  it('blocks deletion while executing and reruns into the canonical Plan route', async () => {
    rerun.mockResolvedValue({ task_id: 'task/new', status: 'PLANNING' })
    renderView()
    const executingRow = screen.getByText('评估 Agent 框架').closest('li')!
    await userEvent.click(within(executingRow).getByRole('button', { name: /^任务操作/ }))
    // Menus are portaled to <body>; scope to the open menu instead of the row.
    expect(within(screen.getByRole('menu')).getByRole('menuitem', { name: '删除任务' })).toBeDisabled()
    await userEvent.keyboard('{Escape}')

    const doneRow = screen.getByText('复核报告证据').closest('li')!
    await userEvent.click(within(doneRow).getByRole('button', { name: /^任务操作/ }))
    await userEvent.click(within(screen.getByRole('menu')).getByRole('menuitem', { name: '重开任务' }))

    await waitFor(() => expect(rerun).toHaveBeenCalledWith('task-3'))
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent('/tasks/task%2Fnew/plan'),
    )
  })
})
