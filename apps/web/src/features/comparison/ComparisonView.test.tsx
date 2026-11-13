import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useComparison, useRecomputeWeights } from '@/api/comparison'
import { useEvidence } from '@/api/evidence'
import { useTask } from '@/api/tasks'
import type { ComparisonMatrix, TaskResponse } from '@/types'

import { ComparisonView } from './ComparisonView'

vi.mock('@/api/comparison', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/comparison')>()
  return { ...actual, useComparison: vi.fn(), useRecomputeWeights: vi.fn() }
})
vi.mock('@/api/evidence', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/evidence')>()
  return { ...actual, useEvidence: vi.fn() }
})
vi.mock('@/api/tasks', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/tasks')>()
  return { ...actual, useTask: vi.fn() }
})

const task: TaskResponse = {
  task_id: 'task-1', goal: 'Compare methods', status: 'REVIEW_REQUIRED', repo_urls: ['repo:a', 'repo:b'], paper_urls: [], output_language: 'zh', template: null,
  permissions: { allow_web_search: false, allow_repo_clone: true, allow_smoke_test: false, allow_dependency_install: false, has_gpu: false, max_runtime_minutes: 30 },
  created_at: '2026-07-14T00:00:00Z', updated_at: '2026-07-14T01:00:00Z',
}

const matrix: ComparisonMatrix = {
  id: 'comparison-1', task_id: 'task-1', repo_urls: ['repo:a', 'repo:b'], dimensions: ['quality', 'maturity'],
  weights: { quality: 0.5, maturity: 0.5 },
  scores: [
    { dimension: 'quality', repo_url: 'repo:a', score: 0.9, rationale: 'Strong evidence', evidence_ids: ['ev-1'], label: 'fact' },
    { dimension: 'maturity', repo_url: 'repo:a', score: 0.7, rationale: 'Limited releases', evidence_ids: ['ev-2'], label: 'inference' },
    { dimension: 'quality', repo_url: 'repo:b', score: 0.6, rationale: 'Mixed results', evidence_ids: ['ev-3'], label: 'inference' },
    { dimension: 'maturity', repo_url: 'repo:b', score: 0.8, rationale: 'Stable releases', evidence_ids: ['ev-4'], label: 'fact' },
  ],
  rankings: [
    { repo_url: 'repo:a', repo_name: 'Repository A', weighted_total: 0.8, per_dimension: { quality: 0.9, maturity: 0.7 } },
    { repo_url: 'repo:b', repo_name: 'Repository B', weighted_total: 0.7, per_dimension: { quality: 0.6, maturity: 0.8 } },
  ],
  recommendation: 'Use Repository A for quality-sensitive prototypes.',
  limitations: ['No bounded runtime benchmark'],
  recommendation_evidence_ids: ['ev-1'],
  generated_at: '2026-07-14T01:00:00Z',
}

const recompute = vi.fn()

describe('ComparisonView', () => {
  it('rejects negative and blank weights, permits a zero weight with a valid total', async () => {
    render(<MemoryRouter><ComparisonView taskId="task-1" /></MemoryRouter>)
    await userEvent.click(screen.getByText('权重编辑'))
    const quality = screen.getByRole('spinbutton', { name: '权重 quality' })
    const maturity = screen.getByRole('spinbutton', { name: '权重 maturity' })
    await userEvent.clear(quality)
    await userEvent.type(quality, '-0.5')
    expect(screen.getByRole('button', { name: '应用权重' })).toBeDisabled()
    await userEvent.clear(quality)
    await userEvent.clear(maturity)
    await userEvent.type(maturity, '1')
    expect(screen.getByRole('button', { name: '应用权重' })).toBeDisabled()
    expect(recompute).not.toHaveBeenCalled()
    await userEvent.type(quality, '0')
    await userEvent.click(screen.getByRole('button', { name: '应用权重' }))
    expect(recompute).toHaveBeenCalledWith({ taskId: 'task-1', payload: { weights: { quality: 0, maturity: 1 } } })
  })
  it('offers focused option and dimension reading before opening the full table', async () => {
    render(<MemoryRouter><ComparisonView taskId="task-1" /></MemoryRouter>)
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '阅读方案' }), 'repo:b')
    expect(screen.getByRole('region', { name: '逐项阅读' })).toHaveTextContent('Mixed results')
    expect(screen.getByRole('region', { name: '逐项阅读' })).not.toHaveTextContent('Strong evidence')
    await userEvent.click(screen.getByRole('radio', { name: '按维度' }))
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '阅读维度' }), 'maturity')
    expect(screen.getByRole('region', { name: '逐项阅读' })).toHaveTextContent('Stable releases')
    expect(screen.getByRole('region', { name: '逐项阅读' })).toHaveTextContent('Limited releases')
  })
  beforeEach(() => {
    recompute.mockReset()
    recompute.mockResolvedValue(matrix)
    vi.mocked(useTask).mockReturnValue({ data: task, isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)
    vi.mocked(useComparison).mockReturnValue({ data: matrix, isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)
    vi.mocked(useEvidence).mockReturnValue({ data: [], isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)
    vi.mocked(useRecomputeWeights).mockReturnValue({ mutateAsync: recompute, isPending: false } as never)
  })

  it('prioritizes ranking, scenario recommendation, limitations, and evidence rationales', () => {
    render(<MemoryRouter><ComparisonView taskId="task-1" /></MemoryRouter>)

    expect(screen.getByRole('heading', { name: '加权排名' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Repository A' })).toBeInTheDocument()
    expect(screen.getByText('Use Repository A for quality-sensitive prototypes.')).toBeInTheDocument()
    expect(screen.getByText('No bounded runtime benchmark')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: '逐项阅读' })).getByText('Strong evidence')).toBeInTheDocument()
    const evidenceLinks = screen.getAllByRole('link').filter((link) => link.getAttribute('href') === '/tasks/task-1/evidence?evidence=ev-1')
    expect(evidenceLinks).not.toHaveLength(0)
    for (const link of evidenceLinks) {
      expect(link).toHaveTextContent(/^来源 \d+$/)
      expect(link.textContent).not.toContain('ev-1') // no internal ids shown
    }
  })

  it('makes the total constraint explicit and blocks invalid weight mutation', async () => {
    render(<MemoryRouter><ComparisonView taskId="task-1" /></MemoryRouter>)

    await userEvent.click(screen.getByText('权重编辑'))
    expect(screen.getByText('权重总和 1.00')).toBeInTheDocument()
    const quality = screen.getByRole('spinbutton', { name: '权重 quality' })
    await userEvent.clear(quality)
    await userEvent.type(quality, '0.7')
    expect(screen.getByText('权重总和 1.20')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '应用权重' })).toBeDisabled()
    expect(recompute).not.toHaveBeenCalled()

    await userEvent.clear(quality)
    await userEvent.type(quality, '0.5')
    await userEvent.click(screen.getByRole('button', { name: '应用权重' }))
    await waitFor(() => expect(recompute).toHaveBeenCalledWith({
      taskId: 'task-1',
      payload: { weights: { quality: 0.5, maturity: 0.5 } },
    }))
  })

  it('shows a verdict and highlights the leading cell in each dimension', () => {
    render(<MemoryRouter><ComparisonView taskId="task-1" /></MemoryRouter>)

    expect(screen.getByRole('note')).toHaveTextContent('当前权重下 Repository A 得分最高（0.80）')
    const rows = document.querySelectorAll('.mo-data-table tbody tr')
    expect(rows[0]?.querySelectorAll('td')[0]).toHaveAttribute('data-highlight')
    expect(rows[0]?.querySelectorAll('td')[1]).not.toHaveAttribute('data-highlight')
    expect(rows[1]?.querySelectorAll('td')[0]).not.toHaveAttribute('data-highlight')
    expect(rows[1]?.querySelectorAll('td')[1]).toHaveAttribute('data-highlight')
  })

  it('renders recommendation emphasis instead of literal asterisks', () => {
    vi.mocked(useComparison).mockReturnValue({
      data: { ...matrix, recommendation: 'Prefer **Repository A** when quality matters.' },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never)
    render(<MemoryRouter><ComparisonView taskId="task-1" /></MemoryRouter>)

    expect(screen.getByText('Repository A', { selector: 'strong' })).toBeInTheDocument()
    expect(screen.queryByText(/\*\*/)).not.toBeInTheDocument()
  })
})
