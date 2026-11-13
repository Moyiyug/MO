import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createElement, type ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { subscribeEvents, useApproveStep, useStartExecution } from '@/api/events'
import { useReportProgress } from '@/api/reportV3'
import { usePlan, useTask } from '@/api/tasks'
import { useWorkflowStore } from '@/stores/workflowStore'
import type { NodeEvent, Plan, TaskResponse } from '@/types'

import { WorkflowView } from './WorkflowView'

vi.mock('@/api/tasks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/tasks')>()
  return { ...actual, usePlan: vi.fn(), useTask: vi.fn() }
})

vi.mock('@/api/events', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/events')>()
  return {
    ...actual,
    subscribeEvents: vi.fn(),
    useApproveStep: vi.fn(),
    useStartExecution: vi.fn(),
  }
})

vi.mock('@/api/reportV3', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/reportV3')>()
  return { ...actual, useReportProgress: vi.fn() }
})

vi.mock('@xyflow/react', () => ({
  ReactFlowProvider: ({ children }: { children: ReactNode }) => children,
  ReactFlow: ({ nodes }: { nodes: Array<{ id: string }> }) =>
    createElement('div', { 'data-testid': 'workflow-graph' }, nodes.map((node) => node.id).join(',')),
  Background: () => null,
  Controls: () => null,
  useNodesState: (initial: unknown[]) => [initial, vi.fn(), vi.fn()],
  useEdgesState: (initial: unknown[]) => [initial, vi.fn(), vi.fn()],
  useNodesInitialized: () => true,
  useReactFlow: () => ({ fitView }),
}))

const task: TaskResponse = {
  task_id: 'task-1',
  goal: 'Review workflow control',
  status: 'EXECUTING',
  repo_urls: ['https://github.com/owner/repo'],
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
  blocking: {
    kind: 'step_approval',
    interrupt_id: 'interrupt-1',
    approval_scope: { version: 1, action: 'repo_clone', fingerprint: 'sha256:clone', targets: [{ repo_url: 'https://github.com/owner/repo' }], consequences: '下载仓库并继续研究' },
    node: 'repo_ingest',
    reason: 'Repository metadata',
    required_action: 'Approve repository access',
  },
}

const plan: Plan = {
  id: 'plan-1',
  task_id: task.task_id,
  task_summary: task.goal,
  confirmed_context: [],
  unknowns: [],
  clarifying_questions: [],
  proposed_steps: [
    {
      id: 'step-1',
      node_id: 'repo_ingest',
      title: '读取仓库资料',
      description: 'Read repository evidence',
      tool: 'repo_ingest',
      risk_level: 'high',
      requires_approval: true,
      expected_outputs: [],
      depends_on: [],
      user_editable: true,
      status: 'approved',
    },
  ],
  report_rubric: { weights: { reproducibility: 1 } },
  risk_summary: [],
  approval_required: true,
  repo_candidates: [],
  created_at: '2026-07-14T00:00:00Z',
}

const waitingEvent: NodeEvent = {
  task_id: task.task_id,
  seq: 3,
  node: 'repo_ingest',
  status: 'waiting_user',
  input_summary: 'Repository metadata',
  output_summary: null,
  evidence_ids: [],
  logs: [],
  error_message: null,
  next_action: 'Approve repository access',
  created_at: '2026-07-14T01:01:00Z',
}

let eventHandler: ((event: NodeEvent) => void) | undefined
const approve = vi.fn()
const fitView = vi.fn()

function wrapper(queryClient: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client: queryClient }, children)
  }
}

function renderView(currentTask = task, refetch: () => unknown = vi.fn()) {
  vi.mocked(useTask).mockReturnValue({
    data: currentTask,
    isLoading: false,
    isError: false,
    error: null,
    refetch,
  } as never)
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <MemoryRouter>
      <WorkflowView taskId={task.task_id} />
    </MemoryRouter>,
    { wrapper: wrapper(queryClient) },
  )
}

describe('WorkflowView', () => {
  beforeEach(() => {
    eventHandler = undefined
    approve.mockReset()
    fitView.mockReset()
    approve.mockResolvedValue({ task_id: task.task_id, step_id: 'repo_ingest', status: 'approved' })
    useWorkflowStore.getState().reset(task.task_id)
    vi.mocked(usePlan).mockReturnValue({
      data: plan,
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never)
    vi.mocked(useApproveStep).mockReturnValue({ mutateAsync: approve, isPending: false } as never)
    vi.mocked(useStartExecution).mockReturnValue({ mutateAsync: vi.fn(), isPending: false } as never)
    vi.mocked(useReportProgress).mockReturnValue({
      data: {
        task_id: task.task_id,
        status: 'not_started',
        phase: 'not_started',
        phase_label: '尚未开始',
        message: '报告生成尚未开始。',
        progress_percent: 0,
        phase_index: 0,
        phase_count: 8,
        phase_completed_items: null,
        phase_total_items: null,
        current_section_key: null,
        current_section_label: null,
        started_at: null,
        updated_at: null,
        observed_at: '2026-08-10T12:00:00Z',
        elapsed_seconds: 0,
        stage_elapsed_seconds: 0,
        estimated_remaining_seconds_low: null,
        estimated_remaining_seconds_high: null,
        wait_state: 'idle',
        can_leave_page: false,
      },
      dataUpdatedAt: Date.parse('2026-08-10T12:00:00Z'),
      isError: false,
      isLoading: false,
    } as never)
    vi.mocked(subscribeEvents).mockImplementation((_taskId, onEvent) => {
      eventHandler = onEvent
      return vi.fn()
    })
  })

  it('opens the matching approval detail from authoritative waiting-user SSE', async () => {
    renderView({
      ...task,
      blocking: {
        ...task.blocking!,
        kind: 'step_approval',
        node: 'repo_ingest',
        reason: 'INDEX_EXPANSION_APPROVAL_REQUIRED',
      },
    })
    await waitFor(() => expect(eventHandler).toBeDefined())

    act(() => eventHandler?.(waitingEvent))

    const card = await screen.findByRole('group', { name: '这个仓库比较大，需要你确认' })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    await userEvent.click(within(card).getByRole('button', { name: '继续建立索引' }))
    await waitFor(() =>
      expect(approve).toHaveBeenCalledWith({
        taskId: task.task_id,
        stepId: 'repo_ingest',
        approved: true,
        interruptId: 'interrupt-1', approvalFingerprint: 'sha256:clone',
      }),
    )
  })

  it('puts the authorization object before the decision and disables replay after acceptance', async () => {
    renderView()
    act(() => eventHandler?.({ ...waitingEvent, input_summary: 'Full object being authorized' }))
    const card = screen.getByRole('group', { name: '这一步需要你确认' })
    expect(within(card).getByText('Full object being authorized')).toBeVisible()
    expect(within(card).getByText('Approve repository access')).toBeVisible()
    const allow = within(card).getByRole('button', { name: '批准并继续' })
    await userEvent.click(allow)
    expect(allow).toBeDisabled()
    expect(screen.getByRole('list', { name: '执行步骤' })).toHaveTextContent('等待')
    expect(approve).toHaveBeenCalledTimes(1)
  })

  it('lets the authoritative blocker supersede an older running event', () => {
    renderView()
    act(() => eventHandler?.({ ...waitingEvent, status: 'running' }))
    expect(screen.getByRole('button', { name: '批准并继续' })).toBeEnabled()
    expect(screen.getByRole('list', { name: '执行步骤' }).querySelector('li')).toHaveAttribute('data-status', 'waiting_user')
  })

  it('reconciles stale waiting after a terminal GET without making it successful', async () => {
    renderView({ ...task, status: 'REPORT_DRAFT', blocking: null })
    act(() => eventHandler?.({ ...waitingEvent, seq: 1 }))
    act(() => eventHandler?.({ ...waitingEvent, node: 'report_writer', status: 'completed', seq: 3 }))
    act(() => eventHandler?.({ ...waitingEvent, status: 'completed', seq: 2 }))
    const row = screen.getByRole('list', { name: '执行步骤' }).querySelector('li')!
    expect(row).not.toHaveAttribute('data-current')
    expect(row).toHaveAttribute('data-status', 'pending')
    expect(within(row).getByText('状态未确认')).toBeVisible()
    expect(screen.queryByRole('button', { name: '批准并继续' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('步骤状态')).toHaveTextContent('已完成 0 / 1 步')
    expect(useWorkflowStore.getState().lastSeq).toBe(3)
    await userEvent.click(within(row).getByRole('button', { name: '详情' }))
    const detail = await screen.findByRole('dialog', { name: '读取仓库资料' })
    expect(within(detail).getByText('状态未确认')).toBeVisible()
    expect(within(detail).queryByText('Approve repository access')).not.toBeInTheDocument()
  })

  it('shows one step title and a concrete action without repeating generic permission messages', () => {
    renderView({ ...task, blocking: { ...task.blocking!, reason: '执行测试命令需要单独许可', required_action: 'approve_step' } })
    act(() => eventHandler?.({ ...waitingEvent, input_summary: '需要批准本次验证步骤', next_action: 'approve_step' }))
    const card = screen.getByRole('group', { name: '这一步需要你确认' })
    expect(within(card).getByRole('heading', { name: '下载仓库' })).toBeVisible()
    expect(within(card).queryByText('读取仓库资料')).not.toBeInTheDocument()
    expect(within(card).queryByText('这一步需要你确认')).not.toBeInTheDocument()
    expect(within(card).queryByText('需要批准本次验证步骤')).not.toBeInTheDocument()
    expect(within(card).queryByText('执行测试命令需要单独许可')).not.toBeInTheDocument()
    expect(within(card).getByText('https://github.com/owner/repo')).toBeVisible()
    expect(within(card).getByText('下载仓库并继续研究')).toBeVisible()
    expect(screen.queryByText('approve_step')).not.toBeInTheDocument()
  })

  it('retains specific approval exceptions once beside the full objects', () => {
    const reason = '仓库超过时间预算，本次需要额外 120 秒。'
    renderView({ ...task, blocking: { ...task.blocking!, reason, required_action: 'approve_step' } })
    act(() => eventHandler?.({ ...waitingEvent, input_summary: reason, next_action: 'approve_step' }))
    const card = screen.getByRole('group', { name: '这一步需要你确认' })
    expect(within(card).getAllByText(reason)).toHaveLength(1)
    expect(within(card).getByRole('list', { name: '此次授权的完整对象' })).toHaveTextContent('https://github.com/owner/repo')
  })

  it('waits for an explicit recovery start with the context read from the task', async () => {
    const start = vi.fn().mockResolvedValue({ status: 'EXECUTING' })
    vi.mocked(useStartExecution).mockReturnValue({ mutateAsync: start, isPending: false } as never)
    const context = {
      interrupt_id: 'report-interrupt',
      expected_plan_version: 4,
      expected_input_fingerprint: 'sha256:frozen',
    }
    renderView({
      ...task,
      status: 'PLAN_APPROVED',
      blocking: { kind: 'report_recovery' },
      execution_context: context,
    })
    expect(start).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: '开始执行' }))
    expect(start).toHaveBeenCalledTimes(1)
    expect(start).toHaveBeenCalledWith({ taskId: task.task_id, context })
  })

  it('allows refusal when the service has not projected the sandbox commands', () => {
    const sandboxStep = {
      ...plan.proposed_steps[0],
      node_id: 'sandbox_runner',
      tool: 'sandbox_runner' as const,
      title: '运行冒烟测试',
    }
    vi.mocked(usePlan).mockReturnValue({ data: { ...plan, proposed_steps: [sandboxStep] }, refetch: vi.fn() } as never)
    renderView({ ...task, blocking: { kind: 'step_approval', node: 'sandbox_runner' } })
    const card = screen.getByRole('group', { name: '这一步需要你确认' })
    expect(within(card).getByText(/尚未提供此次待运行的完整命令/)).toBeVisible()
    expect(within(card).queryByRole('button', { name: '批准并继续' })).not.toBeInTheDocument()
    expect(within(card).getByRole('button', { name: '拒绝' })).toBeEnabled()
  })

  it('shows complete persisted sandbox commands and binds approval to that interrupt', async () => {
    const command = `python -m pytest ${'test_long_case '.repeat(100)}`
    const sandboxStep = { ...plan.proposed_steps[0], node_id: 'sandbox_runner', tool: 'sandbox_runner' as const }
    vi.mocked(usePlan).mockReturnValue({ data: { ...plan, proposed_steps: [sandboxStep] }, refetch: vi.fn() } as never)
    renderView({ ...task, blocking: {
      kind: 'step_approval', node: 'sandbox_runner', interrupt_id: 'interrupt-exact',
      approval_scope: { version: 1, action: 'smoke_test', fingerprint: 'sha256:exact',
        targets: [{ repo_url: 'https://github.com/owner/repo', command }],
        consequences: '批准后运行以下命令并恢复工作流。' },
    } } as TaskResponse)
    const card = screen.getByRole('group', { name: '这一步需要你确认' })
    expect(within(card).getByText(command.trim())).toBeVisible()
    expect(within(card).getByText('批准后运行以下命令并恢复工作流。')).toBeVisible()
    await userEvent.click(within(card).getByRole('button', { name: '批准并继续' }))
    expect(approve).toHaveBeenCalledWith({ taskId: task.task_id, stepId: 'sandbox_runner', approved: true,
      interruptId: 'interrupt-exact', approvalFingerprint: 'sha256:exact' })
  })

  it('does not infer the approved node from a waiting event when the binding omits it', () => {
    renderView({ ...task, blocking: { ...task.blocking!, node: null } })
    act(() => eventHandler?.(waitingEvent))
    const card = screen.getByRole('group', { name: '这一步需要你确认' })
    expect(within(card).queryByRole('button', { name: '批准并继续' })).not.toBeInTheDocument()
    expect(within(card).getByRole('button', { name: '拒绝' })).toBeEnabled()
  })

  it('keeps the dependency graph closed until requested and drops the side step list', async () => {
    renderView()
    expect(screen.queryByTestId('workflow-graph')).not.toBeInTheDocument()
    expect(screen.queryByText('步骤列表')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '查看依赖关系' }))
    expect(await screen.findByTestId('workflow-graph')).toBeInTheDocument()
  })

  it('refetches the task when a node starts waiting so the blocking info (approve control) arrives', async () => {
    const refetch = vi.fn()
    renderView(task, refetch)
    await waitFor(() => expect(eventHandler).toBeDefined())
    refetch.mockClear()

    act(() => eventHandler?.(waitingEvent))

    await waitFor(() => expect(refetch).toHaveBeenCalled())
  })

  it('does not treat a paused report as a step approval', async () => {
    vi.mocked(usePlan).mockReturnValue({
      data: {
        ...plan,
        proposed_steps: [
          ...plan.proposed_steps,
          {
            id: 'step-report',
            node_id: 'report_writer',
            title: '报告生成',
            description: 'Write the report',
            tool: 'report_writer',
            risk_level: 'medium',
            requires_approval: true,
            expected_outputs: [],
            depends_on: [],
            user_editable: false,
            status: 'approved',
          },
        ],
      },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never)
    vi.mocked(useReportProgress).mockReturnValue({
      data: {
        task_id: task.task_id,
        status: 'needs_review',
        phase: 'writing',
        phase_label: '撰写',
        message: '报告生成已暂停，等待决定后才能继续。',
        progress_percent: 40,
        phase_index: 3,
        phase_count: 8,
        phase_completed_items: null,
        phase_total_items: null,
        current_section_key: null,
        current_section_label: null,
        started_at: null,
        updated_at: null,
        observed_at: '2026-08-10T12:00:00Z',
        elapsed_seconds: 10,
        stage_elapsed_seconds: 0,
        estimated_remaining_seconds_low: null,
        estimated_remaining_seconds_high: null,
        wait_state: 'needs_review',
        can_leave_page: false,
        recovery: {
          interrupt_id: 'interrupt-1',
          expected_plan_version: 1,
          expected_manifest_fingerprint: 'sha256:abc',
          failure_code: 'MODEL_RETRYABLE_FAILURE',
          allowed_actions: ['approve_retry', 'reject'],
          requires_unknown_charge_ack: false,
          available_actions: [],
        },
      },
      dataUpdatedAt: Date.now(),
      isError: false,
      isLoading: false,
    } as never)

    renderView({
      ...task,
      status: 'EXECUTING',
      blocking: {
        kind: 'report_recovery',
        node: 'report_writer',
        reason: 'report generation needs an approved retry',
        required_action: 'approve a bounded retry or return to the plan',
      },
    })
    await waitFor(() => expect(eventHandler).toBeDefined())
    act(() => eventHandler?.({ ...waitingEvent, node: 'report_writer', seq: 4 }))

    const timeline = screen.getByRole('list', { name: '执行步骤' })
    const reportRow = within(timeline).getByText(/报告生成/).closest('li')
    await userEvent.click(within(reportRow as HTMLElement).getByRole('button', { name: '详情' }))
    const drawer = await screen.findByRole('dialog', { name: '报告生成' })
    expect(within(drawer).queryByRole('button', { name: '批准步骤' })).not.toBeInTheDocument()
    expect(within(drawer).getByText(/恢复面板/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: '返回计划审阅' })).not.toBeInTheDocument()
    expect(screen.getByText(/请在下方恢复面板里决定是否重试/)).toBeInTheDocument()
  })

  it('keeps canonical replan and report links driven by task state', () => {
    const { unmount } = renderView({ ...task, status: 'FAILED', blocking: null })

    expect(screen.getByRole('link', { name: '返回计划' })).toHaveAttribute(
      'href',
      '/tasks/task-1/plan',
    )
    unmount()
    renderView({ ...task, status: 'REPORT_DRAFT', blocking: null })
    expect(screen.getAllByRole('link', { name: '查看报告' })).not.toHaveLength(0)
    for (const link of screen.getAllByRole('link', { name: '查看报告' })) {
      expect(link).toHaveAttribute('href', '/tasks/task-1/report')
    }
  })

  it('shows durable report progress and long-wait guidance during generation', () => {
    vi.mocked(useReportProgress).mockReturnValue({
      data: {
        task_id: task.task_id,
        status: 'running',
        phase: 'section_writing',
        phase_label: '分章节撰写',
        message: '正在处理“研究全景”章节。',
        progress_percent: 36,
        phase_index: 4,
        phase_count: 8,
        phase_completed_items: 2,
        phase_total_items: 8,
        current_section_key: 'research_landscape',
        current_section_label: '研究全景',
        started_at: '2026-08-10T11:40:00Z',
        updated_at: '2026-08-10T11:54:00Z',
        observed_at: '2026-08-10T12:00:00Z',
        elapsed_seconds: 1200,
        stage_elapsed_seconds: 360,
        estimated_remaining_seconds_low: 600,
        estimated_remaining_seconds_high: 1200,
        wait_state: 'long_running',
        can_leave_page: true,
      },
      dataUpdatedAt: Date.parse('2026-08-10T12:00:00Z'),
      isError: false,
      isLoading: false,
    } as never)

    renderView()

    expect(screen.getByRole('progressbar', { name: '最终报告生成进度' })).toHaveAttribute(
      'aria-valuenow',
      '36',
    )
    expect(screen.getByText('已完成 2 / 8 个章节')).toBeInTheDocument()
    expect(screen.getByText(/可以安全离开此页面/)).toBeInTheDocument()
  })

  it('hides the live progress card and stops timing once generation is not running', () => {
    vi.mocked(useReportProgress).mockReturnValue({
      data: {
        task_id: task.task_id,
        status: 'needs_review',
        phase: 'outline',
        phase_label: '规划教学型大纲',
        message: '报告生成已暂停，需要检查当前阶段后再继续。',
        progress_percent: 8,
        phase_index: 2,
        phase_count: 8,
        phase_completed_items: null,
        phase_total_items: null,
        current_section_key: null,
        current_section_label: null,
        started_at: '2026-08-10T11:40:00Z',
        updated_at: '2026-08-10T11:59:00Z',
        observed_at: '2026-08-10T12:00:00Z',
        elapsed_seconds: 1140,
        stage_elapsed_seconds: 0,
        estimated_remaining_seconds_low: null,
        estimated_remaining_seconds_high: null,
        wait_state: 'needs_review',
        can_leave_page: false,
      },
      dataUpdatedAt: Date.parse('2026-08-10T12:00:00Z'),
      isError: false,
      isLoading: false,
    } as never)

    renderView()

    expect(
      screen.queryByRole('progressbar', { name: '最终报告生成进度' }),
    ).not.toBeInTheDocument()
    expect(screen.queryByText(/已用时/)).not.toBeInTheDocument()
    expect(
      screen.getByText('报告生成已暂停，需要检查当前阶段后再继续。'),
    ).toBeInTheDocument()
  })

  it('keeps one event subscription when the task query object changes', async () => {
    const refetch = vi.fn()
    let subscriptions = 0
    vi.mocked(useTask).mockImplementation(
      () =>
        ({
          data: task,
          isLoading: false,
          isError: false,
          error: null,
          refetch,
        }) as never,
    )
    vi.mocked(subscribeEvents).mockImplementation((_taskId, onEvent) => {
      subscriptions += 1
      eventHandler = onEvent
      return vi.fn()
    })
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    const view = render(
      <MemoryRouter>
        <WorkflowView taskId={task.task_id} />
      </MemoryRouter>,
      { wrapper: wrapper(queryClient) },
    )
    await waitFor(() => expect(subscriptions).toBe(1))

    for (let renderCount = 0; renderCount < 100; renderCount += 1) {
      view.rerender(
        <MemoryRouter>
          <WorkflowView taskId={task.task_id} />
        </MemoryRouter>,
      )
    }
    act(() => eventHandler?.(waitingEvent))
    act(() => eventHandler?.({ ...waitingEvent, seq: 4, status: 'running' }))
    act(() => eventHandler?.({ ...waitingEvent, seq: 4, status: 'failed' }))
    expect(useWorkflowStore.getState().nodeStatuses.repo_ingest).toBe('running')
    expect(subscriptions).toBe(1)
  })

  it('backs off failed event streams and does not reconnect after unmount', async () => {
    vi.useFakeTimers()
    const closes: Array<ReturnType<typeof vi.fn>> = []
    let failStream: (() => void) | undefined
    vi.mocked(subscribeEvents).mockImplementation((_taskId, _onEvent, options) => {
      failStream = options?.onError
      const close = vi.fn()
      closes.push(close)
      return close
    })
    const view = renderView()
    await act(async () => {
      await Promise.resolve()
    })
    expect(closes).toHaveLength(1)

    const delays = [2000, 4000, 8000, 16000, 30000, 30000]
    let openStreams = 1
    for (const delay of delays) {
      act(() => failStream?.())
      expect(vi.getTimerCount()).toBe(1)
      await act(async () => {
        vi.advanceTimersByTime(delay - 1)
      })
      expect(closes).toHaveLength(openStreams)
      await act(async () => {
        vi.advanceTimersByTime(1)
      })
      openStreams += 1
      expect(closes).toHaveLength(openStreams)
    }

    view.unmount()
    const stopped = closes.length
    await act(async () => {
      vi.advanceTimersByTime(60_000)
    })
    expect(closes).toHaveLength(stopped)
    vi.useRealTimers()
  })

  it('closes the previous event stream when the task changes', async () => {
    const closes: Array<ReturnType<typeof vi.fn>> = []
    vi.mocked(subscribeEvents).mockImplementation(() => {
      const close = vi.fn()
      closes.push(close)
      return close
    })
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    const view = render(
      <MemoryRouter>
        <WorkflowView taskId="task-1" />
      </MemoryRouter>,
      { wrapper: wrapper(queryClient) },
    )
    await waitFor(() => expect(closes).toHaveLength(1))
    view.rerender(
      <MemoryRouter>
        <WorkflowView taskId="task-2" />
      </MemoryRouter>,
    )
    await waitFor(() => expect(closes).toHaveLength(2))
    expect(closes[0]).toHaveBeenCalled()
  })
})
