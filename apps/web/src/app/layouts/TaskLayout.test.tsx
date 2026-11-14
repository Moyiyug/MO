import { fireEvent, render, screen, within } from '@testing-library/react'
import {
  createMemoryRouter,
  Link,
  RouterProvider,
  useLocation,
  useNavigate,
  useOutletContext,
} from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useTask } from '@/api/tasks'
import { useProposalSource } from '@/api/proposals'
import type { TaskResponse } from '@/types/task'

import { AgentLayout } from './AgentLayout'
import TaskLayoutSource from './TaskLayout.tsx?raw'
import {
  TaskLayout,
  type TaskLayoutOutletContext,
} from './TaskLayout'

vi.mock('@/api/tasks', () => ({
  useTask: vi.fn(),
}))

vi.mock('@/api/proposals', () => ({ useProposalSource: vi.fn() }))

const scrollIntoView = vi.fn()
Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
  configurable: true,
  value: scrollIntoView,
})

const TASK: TaskResponse = {
  task_id: 'task/1',
  goal: 'Compare research methods',
  status: 'EXECUTING',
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
  created_at: '2026-07-13T00:00:00Z',
  updated_at: '2026-07-13T00:00:00Z',
}

function OutletTaskProbe() {
  const { task } = useOutletContext<TaskLayoutOutletContext>()
  return <p>Outlet task: {task.task_id} / {task.status}</p>
}

function renderTaskLayout() {
  const router = createMemoryRouter(
    [
      {
        path: '/tasks/:taskId',
        element: (
          <TaskLayout
            availability={{
              artifacts: false,
              evidence: true,
              comparison: false,
              report: false,
            }}
            primaryAction={<button type="button">处理当前任务</button>}
          />
        ),
        children: [
          {
            path: 'workflow',
            element: (
              <>
                <p>Workflow route content</p>
                <OutletTaskProbe />
              </>
            ),
          },
        ],
      },
    ],
    { initialEntries: ['/tasks/task%2F1/workflow'] },
  )

  render(<RouterProvider router={router} />)
}

function renderTaskLayoutWithDefaultAvailability() {
  const router = createMemoryRouter(
    [
      {
        path: '/tasks/:taskId',
        element: <TaskLayout />,
        children: [{ path: 'report', element: <p>Report route content</p> }],
      },
    ],
    { initialEntries: ['/tasks/task%2F1/report'] },
  )

  render(<RouterProvider router={router} />)
}

function renderTaskLayoutAt(path: string) {
  const router = createMemoryRouter(
    [
      {
        path: '/tasks/:taskId',
        element: <TaskLayout />,
        children: [
          { path: 'plan', element: <p>Plan route content</p> },
          { path: 'workflow', element: <p>Workflow route content</p> },
        ],
      },
    ],
    { initialEntries: [path] },
  )

  render(<RouterProvider router={router} />)
}

describe('TaskLayout', () => {
  beforeEach(() => {
    vi.mocked(useTask).mockReset()
    scrollIntoView.mockReset()
  })

  it.each([true, false])('returns to the task only when the source was opened from it (%s)', async (fromTask) => {
    vi.mocked(useTask).mockReturnValue({ data: { ...TASK, proposal_id: 'p1' } } as ReturnType<typeof useTask>)
    vi.mocked(useProposalSource).mockReturnValue({
      data: { conversation_id: 'c1' },
    } as ReturnType<typeof useProposalSource>)
    function ProposalHeaderProbe() {
      const { state } = useLocation()
      const navigate = useNavigate()
      return <Link to="/proposals" onClick={(event) => {
        if (!state?.returnToPreviousEntry) return
        event.preventDefault()
        void navigate(-1)
      }}>返回开题</Link>
    }
    const taskPath = '/tasks/task%2F1/workflow?mode=read#stage'
    const router = createMemoryRouter([
      { path: '/tasks/:taskId', element: <TaskLayout />, children: [{ path: 'workflow', element: <p>任务阶段</p> }] },
      { path: '/proposals/:conversationId', Component: ProposalHeaderProbe },
      { path: '/proposals', element: <p>开题首页</p> },
    ], { initialEntries: [fromTask ? taskPath : '/proposals/c1'] })
    render(<RouterProvider router={router} />)
    if (fromTask) {
      expect(useProposalSource).toHaveBeenCalledWith('p1')
      fireEvent.click(screen.getByRole('link', { name: '返回来源开题' }))
    }
    fireEvent.click(await screen.findByRole('link', { name: '返回开题' }))
    expect(await screen.findByText(fromTask ? '任务阶段' : '开题首页')).toBeInTheDocument()
    if (fromTask) expect(router.state.location).toMatchObject({ search: '?mode=read', hash: '#stage' })
  })

  it('projects backend task state into one status header and the stage rail', () => {
    vi.mocked(useTask).mockReturnValue({
      data: TASK,
      error: null,
      isError: false,
      isLoading: false,
      refetch: vi.fn(),
    } as never)

    renderTaskLayout()

    expect(useTask).toHaveBeenCalledWith('task/1')
    expect(
      screen.getByRole('heading', { name: 'Compare research methods' }),
    ).toBeInTheDocument()
    expect(screen.getByLabelText('任务状态：执行中')).toBeInTheDocument()

    const primaryAction = screen.getByRole('region', { name: '任务主操作' })
    expect(
      within(primaryAction).getByRole('button', { name: '处理当前任务' }),
    ).toBeInTheDocument()

    const stageRail = screen.getByRole('navigation', { name: '任务阶段' })
    expect(stageRail).toHaveClass('mo-task-stage-rail')
    expect(within(stageRail).getAllByRole('listitem')).toHaveLength(4)
    expect(
      within(stageRail).getByRole('link', { name: '计划，已完成' }),
    ).toHaveAttribute('data-stage-progress', 'completed')
    expect(
      within(stageRail).getByRole('link', { name: '进度，当前阶段' }),
    ).toHaveAttribute('data-stage-progress', 'current')
    expect(
      within(stageRail).getByRole('link', { name: '进度，当前阶段' }),
    ).toHaveAttribute('aria-current', 'step')
    expect(scrollIntoView).not.toHaveBeenCalled()
    expect(
      within(stageRail).getByRole('link', { name: '依据，后续阶段' }),
    ).toHaveAttribute('data-stage-progress', 'upcoming')
    expect(
      within(stageRail).getByRole('link', { name: '依据，后续阶段' }),
    ).toHaveAttribute('href', '/tasks/task%2F1/basis')
    expect(
      within(stageRail).getByText('报告').closest('[aria-disabled="true"]'),
    ).toBeInTheDocument()
    expect(screen.getByText('Workflow route content')).toBeInTheDocument()
    expect(screen.getByText('Outlet task: task/1 / EXECUTING')).toBeInTheDocument()

    const taskLayout = screen
      .getByRole('heading', { name: 'Compare research methods' })
      .closest('header')?.parentElement
    expect(taskLayout).toHaveClass('mo-task-workspace')
    expect(
      screen.getByRole('heading', { name: 'Compare research methods' }).closest('header'),
    ).toHaveClass('mo-task-context')
    expect(screen.getByRole('region', { name: '任务工作区' })).toHaveClass(
      'mo-task-surface',
    )
    expect(taskLayout).not.toHaveClass('h-full', 'overflow-hidden')

    // 阶段栏高亮跟随当前 URL（问题 1 的裁决）；但路由字符串必须仍来自 routePaths，
    // 不允许在布局里手写 '/tasks/' 前缀另造一套路径。
    expect(TaskLayoutSource).toMatch(/\buseLocation\b/)
    expect(TaskLayoutSource).not.toMatch(/['"`]\/tasks\//)
  })

  it('highlights the visited section while the task stage keeps its own progress', () => {
    vi.mocked(useTask).mockReturnValue({
      data: { ...TASK, status: 'FAILED' },
      error: null,
      isError: false,
      isLoading: false,
      refetch: vi.fn(),
    } as never)

    renderTaskLayoutAt('/tasks/task%2F1/plan')

    expect(screen.getByText('Plan route content')).toBeInTheDocument()

    const stageRail = screen.getByRole('navigation', { name: '任务阶段' })
    // 用户正在看的「计划」被高亮，但进度标签仍是"已完成"（任务进度未被改写）。
    expect(
      within(stageRail).getByRole('link', { name: '计划，已完成' }),
    ).toHaveAttribute('aria-current', 'step')
    expect(
      within(stageRail).getByRole('link', { name: '计划，已完成' }),
    ).toHaveAttribute('data-stage-progress', 'completed')
    // 任务的当前阶段仍是「进度」，只是不再是导航高亮位。
    expect(
      within(stageRail).getByRole('link', { name: '进度，当前阶段' }),
    ).not.toHaveAttribute('aria-current')
    expect(
      within(stageRail).getByRole('link', { name: '进度，当前阶段' }),
    ).toHaveAttribute('data-stage-progress', 'current')
  })

  it.each([
    'WAITING_USER_CLARIFICATION',
    'WAITING_USER_APPROVAL',
    'REPLANNING',
  ] as const)('renders Workflow as a non-link while backend status is %s', (status) => {
    vi.mocked(useTask).mockReturnValue({
      data: { ...TASK, status },
      error: null,
      isError: false,
      isLoading: false,
      refetch: vi.fn(),
    } as never)

    renderTaskLayout()

    const stageRail = screen.getByRole('navigation', { name: '任务阶段' })
    expect(
      within(stageRail).queryByRole('link', { name: /进度/ }),
    ).not.toBeInTheDocument()
    expect(
      within(stageRail).getByText('进度').closest('[aria-disabled="true"]'),
    ).toHaveAttribute('data-stage-progress', 'upcoming')
    expect(
      within(stageRail).getByText('依据').closest('[aria-disabled="true"]'),
    ).toBeInTheDocument()
  })

  it.each(['REPORT_DRAFT', 'REVIEW_REQUIRED', 'DONE'] as const)(
    'opens all research output stages by default when backend status is %s',
    (status) => {
      vi.mocked(useTask).mockReturnValue({
        data: { ...TASK, status },
        error: null,
        isError: false,
        isLoading: false,
        refetch: vi.fn(),
      } as never)

      renderTaskLayoutWithDefaultAvailability()

      for (const path of ['report', 'basis']) {
        expect(
          document.querySelector(`a[href="/tasks/task%2F1/${path}"]`),
          `${path} should be available for ${status}`,
        ).toBeInTheDocument()
      }
    },
  )

  it('shows the shared loading state while the backend task is pending', () => {
    vi.mocked(useTask).mockReturnValue({
      data: undefined,
      error: null,
      isError: false,
      isLoading: true,
      refetch: vi.fn(),
    } as never)

    renderTaskLayout()

    expect(screen.getByText('正在加载任务')).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: '任务阶段' })).not.toBeInTheDocument()
  })

  it('shows a retryable shared error state when the backend task query fails', () => {
    vi.mocked(useTask).mockReturnValue({
      data: undefined,
      error: new Error('Task request failed'),
      isError: true,
      isLoading: false,
      refetch: vi.fn(),
    } as never)

    renderTaskLayout()

    expect(screen.getByText('读取失败')).toBeInTheDocument()
    expect(screen.getByText('暂时无法读取所需数据。')).toBeInTheDocument()
    expect(screen.queryByText('Task request failed')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
  })
})

describe('AgentLayout', () => {
  it('keeps conversation navigation separate from task stage navigation', () => {
    const router = createMemoryRouter(
      [
        {
          path: '/agent/:conversationId',
          element: <AgentLayout sidebar={<p>Conversation list</p>} />,
          children: [{ index: true, element: <p>Message timeline</p> }],
        },
      ],
      { initialEntries: ['/agent/c1'] },
    )

    render(<RouterProvider router={router} />)

    expect(screen.getByRole('complementary', { name: '笔记本列表' })).toHaveTextContent(
      'Conversation list',
    )
    expect(screen.getByRole('region', { name: '笔记本' })).toHaveTextContent(
      'Message timeline',
    )
    expect(screen.queryByRole('navigation', { name: '任务阶段' })).not.toBeInTheDocument()
  })
})
