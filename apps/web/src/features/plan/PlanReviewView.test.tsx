import { act, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useRepoCandidates } from '@/api/repoDiscovery'
import { useApprovePlan, useEnsurePlanGeneration, usePlan, usePlanGeneration, useTask } from '@/api/tasks'
import { MOError } from '@/api/client'
import { renderWithProviders } from '@/test/renderWithProviders'
import { CTA_COPY } from '@/lib/uiCopy'
import { usePlanDraftStore } from '@/stores/planDraftStore'
import { DEFAULT_RUBRIC_WEIGHTS } from '@/types/plan'
import type { Plan, PlanGenerationStatus, TaskResponse } from '@/types'

import { PlanReviewView } from './PlanReviewView'

vi.mock('@/api/tasks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/tasks')>()
  return {
    ...actual,
    usePlan: vi.fn(),
    useTask: vi.fn(),
    usePlanGeneration: vi.fn(),
    useEnsurePlanGeneration: vi.fn(),
    useApprovePlan: vi.fn(),
  }
})

vi.mock('@/api/repoDiscovery', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/repoDiscovery')>()
  return { ...actual, useRepoCandidates: vi.fn() }
})

const permissions = {
  allow_web_search: false,
  allow_repo_clone: true,
  allow_smoke_test: false,
  allow_dependency_install: false,
  has_gpu: false,
  max_runtime_minutes: 30,
}

function makeTask(status: TaskResponse['status'], repoUrls: string[] = ['https://github.com/owner/repo']): TaskResponse {
  return {
    task_id: 'task-1',
    goal: '比较两种索引',
    status,
    repo_urls: repoUrls,
    paper_urls: [],
    output_language: 'zh',
    template: null,
    permissions,
    created_at: '2026-07-14T00:00:00Z',
    updated_at: '2026-07-14T01:00:00Z',
  }
}

function makePlan(id: string, questions: Plan['clarifying_questions']): Plan {
  return {
    id,
    task_id: 'task-1',
    task_summary: '比较两种索引的实现差异',
    confirmed_context: ['只看公开仓库'],
    unknowns: [],
    clarifying_questions: questions,
    proposed_steps: [
      {
        id: 'step-1',
        node_id: 'repo_ingest',
        title: '读取仓库',
        description: '读取仓库资料',
        tool: 'repo_ingest',
        risk_level: 'low',
        requires_approval: false,
        expected_outputs: [],
        depends_on: [],
        user_editable: true,
        status: 'pending',
      },
    ],
    report_rubric: { weights: { ...DEFAULT_RUBRIC_WEIGHTS } },
    risk_summary: [],
    approval_required: true,
    repo_candidates: [],
    created_at: '2026-07-14T00:00:00Z',
  }
}

const requiredQuestion = {
  id: 'q1',
  question: '比较范围？',
  options: ['全部', '只看核心'],
  answer: null,
  required: true,
}

function mockQueries(task: TaskResponse, plan: Plan) {
  vi.mocked(useTask).mockReturnValue({
    data: task,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  } as never)
  vi.mocked(usePlan).mockReturnValue({
    data: plan,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  } as never)
  vi.mocked(useRepoCandidates).mockReturnValue({
    data: { candidates: [], discovery_note: null },
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  } as never)
}

const ensureMutate = vi.fn()
const ensureMutateAsync = vi.fn()
const approveMutate = vi.fn()

function mockEnsure() {
  vi.mocked(useEnsurePlanGeneration).mockReturnValue({
    mutate: ensureMutate,
    mutateAsync: ensureMutateAsync,
    isPending: false,
    status: 'idle',
  } as never)
}

function mockGeneration(data: Partial<PlanGenerationStatus> | undefined) {
  vi.mocked(usePlanGeneration).mockReturnValue({
    data: data
      ? { task_id: 'task-1', task_status: 'PLANNING', has_plan: false, state: 'idle', ...data }
      : undefined,
    isLoading: !data,
    isError: false,
    error: null,
    refetch: vi.fn(),
  } as never)
}

function renderWithoutPlan(task: TaskResponse, gen: Partial<PlanGenerationStatus> | undefined) {
  vi.mocked(useTask).mockReturnValue({
    data: task,
    isLoading: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  } as never)
  vi.mocked(usePlan).mockReturnValue({
    data: undefined,
    isLoading: false,
    isError: true,
    error: Object.assign(new Error('plan not found'), { status: 404 }),
    refetch: vi.fn(),
  } as never)
  vi.mocked(useRepoCandidates).mockReturnValue({
    data: undefined,
    isLoading: false,
    isError: true,
    error: null,
    refetch: vi.fn(),
  } as never)
  mockGeneration(gen)
  mockEnsure()
  return renderWithProviders(
    <MemoryRouter>
      <PlanReviewView taskId={task.task_id} />
    </MemoryRouter>,
  )
}

function renderPlan(task: TaskResponse, plan: Plan) {
  mockGeneration({ state: 'ready', has_plan: true })
  mockEnsure()
  mockQueries(task, plan)
  return renderWithProviders(
    <MemoryRouter>
      <PlanReviewView taskId={task.task_id} />
    </MemoryRouter>,
  )
}

describe('PlanReviewView', () => {
  beforeEach(() => {
    usePlanDraftStore.getState().reset()
    ensureMutate.mockReset()
    ensureMutateAsync.mockReset()
    approveMutate.mockReset()
    vi.mocked(useApprovePlan).mockReturnValue({ mutateAsync: approveMutate, isPending: false } as never)
    vi.useRealTimers()
  })

  it('shows generating (not an endless 404 spinner) while a run is in flight', () => {
    renderWithoutPlan(makeTask('PLANNING'), { state: 'running', elapsed_seconds: 4, origin: 'agent' })
    expect(screen.getByText('正在生成研究计划')).toBeInTheDocument()
    expect(screen.getByText(/通常 10–30 秒/)).toBeInTheDocument()
    expect(ensureMutate).not.toHaveBeenCalled()
  })

  it('starts generation once when a PLANNING task has no plan and nothing running', () => {
    const view = renderWithoutPlan(makeTask('PLANNING'), { state: 'idle' })
    expect(ensureMutate).toHaveBeenCalledTimes(1)
    expect(ensureMutate).toHaveBeenCalledWith('task-1')
    view.rerender(
      <MemoryRouter>
        <PlanReviewView taskId="task-1" />
      </MemoryRouter>,
    )
    expect(ensureMutate).toHaveBeenCalledTimes(1)
  })

  it('shows the failure with a retry button instead of spinning', async () => {
    const user = userEvent.setup()
    renderWithoutPlan(makeTask('PLANNING'), { state: 'failed', error: 'model gateway unavailable' })
    expect(screen.getByText('计划生成失败')).toBeInTheDocument()
    expect(screen.getByText(/后台未能生成计划/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '重新生成计划' }))
    expect(ensureMutateAsync).toHaveBeenCalledWith('task-1')
  })

  it('stops spinning after 120 s and offers retry / keep waiting', () => {
    vi.useFakeTimers({ shouldAdvanceTime: false })
    renderWithoutPlan(makeTask('PLANNING'), { state: 'running', elapsed_seconds: 1 })
    expect(screen.getByText('正在生成研究计划')).toBeInTheDocument()
    act(() => {
      vi.advanceTimersByTime(31_000)
    })
    expect(screen.getByText(/比平时慢/)).toBeInTheDocument()
    act(() => {
      vi.advanceTimersByTime(90_000)
    })
    expect(screen.getByText('计划生成超时')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '重试' })).toBeInTheDocument()
    act(() => {
      screen.getByRole('button', { name: '继续等待' }).click()
    })
    expect(screen.getByText('正在生成研究计划')).toBeInTheDocument()
    vi.useRealTimers()
  })

  it('does not auto-start a task outside PLANNING', () => {
    renderWithoutPlan(makeTask('FAILED'), { state: 'idle', task_status: 'FAILED' })
    expect(ensureMutate).not.toHaveBeenCalled()
    expect(screen.getByText('计划还没有开始生成')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '生成计划' })).toBeInTheDocument()
  })

  it('shows clarification first and disables submission until required answers are present', () => {
    renderPlan(makeTask('WAITING_USER_CLARIFICATION'), makePlan('plan-clarify', [requiredQuestion]))
    const primary = screen.getByRole('button', { name: '提交澄清' })
    expect(primary).toBeDisabled()
    expect(screen.getByRole('combobox', { name: /比较范围/ })).toBeVisible()
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
  })

  it('prioritizes submitting clarification when no repository has been selected', async () => {
    renderPlan(makeTask('WAITING_USER_CLARIFICATION', []), makePlan('plan-a', [requiredQuestion]))
    const answer = screen.getByRole('combobox', { name: /比较范围/ })
    await userEvent.selectOptions(answer, '只看核心')
    expect(screen.getByRole('button', { name: '提交澄清' })).toBeEnabled()
    expect(screen.queryByRole('button', { name: '选择调研仓库' })).not.toBeInTheDocument()
  })

  it('lets the reader answer clarifications while the plan is still generating', () => {
    renderPlan(makeTask('PLANNING'), makePlan('plan-planning', [requiredQuestion]))
    expect(screen.getByRole('combobox', { name: /比较范围/ })).toBeEnabled()
    expect(screen.getByTestId('clarification-wait-note')).toBeInTheDocument()
  })

  it('opens the approval dialog from the single primary action', async () => {
    const user = userEvent.setup()
    renderPlan(makeTask('WAITING_USER_APPROVAL'), makePlan('plan-approve', []))
    await user.click(screen.getByRole('button', { name: CTA_COPY.approve }))
    expect(await screen.findByRole('dialog', { name: '确认批准计划？' })).toBeInTheDocument()
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
  })

  it.each([false, true])('keeps the base draft until explicit adoption after a newer read (conflict=%s)', async (conflict) => {
    const old = makePlan('plan-old', [{ ...requiredQuestion, answer: '全部' }])
    const task = makeTask('WAITING_USER_APPROVAL')
    const view = renderPlan(task, old)
    act(() => {
      usePlanDraftStore.getState().setRubricWeight('reproducibility', .55)
      usePlanDraftStore.getState().toggleStep('step-1')
      usePlanDraftStore.getState().setClarificationAnswer('q1', '只看核心')
    })
    if (conflict) {
      approveMutate.mockRejectedValueOnce(new MOError(409, 'CONFLICT', 'changed'))
      await userEvent.click(screen.getByRole('button', { name: CTA_COPY.approve }))
      await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: '批准计划' }))
      expect(await screen.findByText('版本冲突')).toBeVisible()
      expect(screen.getByRole('button', { name: '核对状态' })).toBeEnabled()
      expect(screen.queryByRole('button', { name: '载入新计划并替换草稿' })).not.toBeInTheDocument()
      expect(approveMutate).toHaveBeenCalledWith({ taskId: 'task-1', payload: { expected_plan_id: old.id, rubric_weights: expect.objectContaining({ reproducibility: .55 }), disabled_step_ids: ['step-1'] } })
    }
    const newer = { ...makePlan('plan-new', [{ ...requiredQuestion, answer: '全部' }]), task_summary: '更新后的计划', report_rubric: { weights: { ...DEFAULT_RUBRIC_WEIGHTS, reproducibility: .2 } } }
    mockQueries(task, newer)
    view.rerender(<MemoryRouter><PlanReviewView taskId="task-1" /></MemoryRouter>)
    expect(usePlanDraftStore.getState().initializedForPlanId).toBe(old.id)
    expect(usePlanDraftStore.getState().rubricWeights.reproducibility).toBe(.55)
    expect(usePlanDraftStore.getState().disabledStepIds.has('step-1')).toBe(true)
    expect(usePlanDraftStore.getState().clarificationAnswers.q1).toBe('只看核心')
    await userEvent.click(screen.getByText('计划步骤（共 1 步）'))
    expect(screen.getByRole('checkbox', { name: '启用步骤：读取仓库' })).not.toBeChecked()
    expect(screen.getByRole('button', { name: CTA_COPY.approve })).toBeDisabled()
    expect(view.container.querySelectorAll('[data-feedback]')).toHaveLength(1)
    const adoption = screen.getByRole('button', { name: '载入新计划并替换草稿' })
    expect(adoption.closest('[data-feedback]')).toContainElement(screen.getByRole('button', { name: '核对状态' }))
    expect(screen.queryByText('计划已可审阅。批准后可前往工作流开始执行。')).not.toBeInTheDocument()
    if (conflict) expect(screen.getByText('版本冲突')).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: '载入新计划并替换草稿' }))
    expect(screen.getByText('更新后的计划')).toBeVisible()
    expect(usePlanDraftStore.getState().initializedForPlanId).toBe(newer.id)
    expect(usePlanDraftStore.getState().rubricWeights.reproducibility).toBe(.2)
    expect(usePlanDraftStore.getState().disabledStepIds.size).toBe(0)
    expect(usePlanDraftStore.getState().clarificationAnswers.q1).toBe('全部')
    expect(approveMutate).toHaveBeenCalledTimes(conflict ? 1 : 0)
  })
})
