import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useMetaDefaults } from '@/api/meta'
import { MOError } from '@/api/client'
import { useCreateTask, useGeneratePlan } from '@/api/tasks'
import { DEFAULT_PERMISSIONS } from '@/types/task'

import { TaskCreateView } from './TaskCreateView'

vi.mock('@/api/tasks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/tasks')>()
  return {
    ...actual,
    useCreateTask: vi.fn(),
    useGeneratePlan: vi.fn(),
  }
})

vi.mock('@/api/meta', () => ({
  useMetaDefaults: vi.fn(() => ({ data: undefined })),
}))

const create = vi.fn()
const generatePlan = vi.fn()

function LocationProbe() {
  return <output data-testid="location">{useLocation().pathname}</output>
}

function renderView() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={['/tasks/new']}>
        <TaskCreateView />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('TaskCreateView', () => {
  beforeEach(() => {
    create.mockReset()
    generatePlan.mockReset()
    vi.mocked(useCreateTask).mockReturnValue({ mutateAsync: create, isPending: false } as never)
    vi.mocked(useGeneratePlan).mockReturnValue({ mutateAsync: generatePlan, isPending: false } as never)
    vi.mocked(useMetaDefaults).mockReturnValue({ data: undefined } as never)
  })

  it('keeps advanced conservative permissions collapsed by default', () => {
    renderView()
    expect(screen.getByRole('button', { name: '高级设置' })).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByLabelText('允许联网调研')).not.toBeInTheDocument()
  })

  it('preserves the goal and locks creation when the server receipt is unknown', async () => {
    create.mockRejectedValue(new MOError(0, 'transport_timeout', 'unsafe detail'))
    renderView()
    const goal = screen.getByLabelText('研究目标')
    await userEvent.type(goal, '核对检索边界')
    await userEvent.click(screen.getByRole('button', { name: '创建并开始规划' }))
    expect(await screen.findByText('结果待核对')).toBeInTheDocument()
    expect(goal).toHaveValue('核对检索边界')
    expect(screen.getByRole('button', { name: '创建并开始规划' })).toBeDisabled()
    expect(screen.getByRole('link', { name: '查看任务列表' })).toHaveAttribute('href', '/tasks')
    expect(screen.queryByText('unsafe detail')).not.toBeInTheDocument()
    expect(generatePlan).not.toHaveBeenCalled()
  })

  it('accepts no repository URLs, generates a plan, and navigates to Plan', async () => {
    create.mockResolvedValue({ task_id: 'task/new', status: 'PLANNING' })
    generatePlan.mockResolvedValue({ id: 'plan-1' })
    renderView()

    await userEvent.type(screen.getByLabelText('研究目标'), '调研可复现的 RAG 方法')
    await userEvent.click(screen.getByRole('button', { name: '创建并开始规划' }))

    await waitFor(() =>
      expect(create).toHaveBeenCalledWith({
        goal: '调研可复现的 RAG 方法',
        repo_urls: [],
        paper_urls: [],
        output_language: 'zh',
        template: null,
        permissions: DEFAULT_PERMISSIONS,
        research_mode: 'repo',
      }),
    )
    expect(generatePlan).toHaveBeenCalledWith('task/new')
    expect(screen.getByTestId('location')).toHaveTextContent('/tasks/task%2Fnew/plan')
  })

  it('navigates to Plan right after the task is created without waiting for plan generation', async () => {
    create.mockResolvedValue({ task_id: 'slow-task', status: 'PLANNING' })
    generatePlan.mockReturnValue(new Promise(() => undefined))
    renderView()

    await userEvent.type(screen.getByLabelText('研究目标'), '调研可复现的 RAG 方法')
    await userEvent.click(screen.getByRole('button', { name: '创建并开始规划' }))

    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent('/tasks/slow-task/plan'),
    )
  })

  it('starts from server permission defaults and lets the user clear web search', async () => {
    vi.mocked(useMetaDefaults).mockReturnValue({
      data: {
        permissions: { ...DEFAULT_PERMISSIONS, allow_web_search: true },
      },
    } as never)
    renderView()

    await userEvent.click(screen.getByRole('button', { name: '高级设置' }))
    const webSearch = screen.getByRole('checkbox', { name: '允许联网调研' })
    expect(webSearch).toBeChecked()
    await userEvent.click(webSearch)
    expect(webSearch).not.toBeChecked()
  })

  it('paper-only mode hides repository links and sends research_mode', async () => {
    create.mockResolvedValue({ task_id: 'p1', status: 'PLANNING' })
    renderView()
    await userEvent.click(screen.getByRole('radio', { name: '仅论文' }))
    expect(screen.getByText(/缺口上限 40%/)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText('研究目标'), '综述少步采样')
    await userEvent.click(screen.getByRole('button', { name: '创建并开始规划' }))
    await waitFor(() =>
      expect(create).toHaveBeenCalledWith(expect.objectContaining({ research_mode: 'paper_only', repo_urls: [] })),
    )
  })
})
