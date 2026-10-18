import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useRepoCandidates } from '@/api/repoDiscovery'
import { usePlan, useTask } from '@/api/tasks'
import { renderWithProviders } from '@/test/renderWithProviders'
import { CTA_COPY } from '@/lib/uiCopy'
import { usePlanDraftStore } from '@/stores/planDraftStore'
import { DEFAULT_RUBRIC_WEIGHTS } from '@/types/plan'
import type { Plan, TaskResponse } from '@/types'

import { PlanReviewView } from './PlanReviewView'

vi.mock('@/api/tasks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/tasks')>()
  return { ...actual, usePlan: vi.fn(), useTask: vi.fn() }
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

function renderPlan(task: TaskResponse, plan: Plan) {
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
  })

  it('opens the clarification todo from the primary action', async () => {
    const user = userEvent.setup()
    renderPlan(makeTask('WAITING_USER_CLARIFICATION'), makePlan('plan-clarify', [requiredQuestion]))
    const primary = screen.getByRole('button', { name: /^回答澄清问题$/ })
    await user.click(primary)
    expect(screen.getByRole('combobox', { name: /比较范围/ })).toBeInTheDocument()
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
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
})
