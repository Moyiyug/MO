import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  useConfirmReportSnapshot,
  useReportQuality,
  useReportVersion,
  useReportVersions,
} from '@/api/reportV3'
import {
  QUALITY_DIMENSIONS,
  type ReportQualityEvaluation,
  type ReportSnapshot,
} from '@/types'

import { ReportOverviewView } from './ReportOverviewView'

vi.mock('@/api/reportV3', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/reportV3')>()
  return {
    ...actual,
    useConfirmReportSnapshot: vi.fn(),
    useReportQuality: vi.fn(),
    useReportVersion: vi.fn(),
    useReportVersions: vi.fn(),
  }
})

function snapshot(version: number): ReportSnapshot {
  return {
    id: `snapshot-${version}`, task_id: 'task-1', version, schema_version: '1.0', report_template: 'research_landscape',
    artifact_references: [{ artifact_type: 'decision_memo', artifact_id: `memo-${version}`, version }],
    sections: [
      { key: 'conclusion', title: '结论', markdown: '# Key finding\n\n<script>unsafe()</script>\n\nEvidence-backed conclusion.', primary_artifact_type: 'decision_memo', claims: [], evidence_ids: ['ev-1'], warnings: [] },
      { key: 'gaps_and_contradictions', title: '缺口与矛盾', markdown: 'Open gaps.', primary_artifact_type: 'evidence_map', claims: [], evidence_ids: ['ev-2'], warnings: ['Review contradiction'] },
    ],
    markdown: '# Full report', pending_warnings: ['Pending recommendation remains visible.'], dependency_warnings: ['Paper version unclear.'],
    status: version === 2 ? 'blocked' : 'draft', quality_evaluation_id: version === 2 ? 'quality-2' : 'quality-1',
    provenance: { renderer_name: 'renderer', renderer_version: '1', source_fingerprint: 'safe', generation_reason: 'workflow', model_profile_id: null },
    created_at: '2026-07-14T01:00:00Z', confirmed_at: null, supersedes_id: version > 1 ? `snapshot-${version - 1}` : null,
  }
}

const evaluation: ReportQualityEvaluation = {
  id: 'quality-2', snapshot_id: 'snapshot-2', task_id: 'task-1', evaluator_version: '1', deterministic_gate_passed: false,
  dimensions: QUALITY_DIMENSIONS.map((dimension) => ({ dimension, score: 80, reasons: [], issue_codes: [] })), aggregate_score: 80,
  blocking_issues: [{ code: 'BLOCKED', message: 'Critical blocker', blocking: true, artifact_type: null, claim_id: null, evidence_id: null }],
  non_blocking_issues: [], evaluator_warnings: [], created_at: '2026-07-14T01:00:00Z',
}

const confirm = vi.fn()

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{location.pathname}{location.search}</output>
}

describe('ReportOverviewView', () => {
  beforeEach(() => {
    confirm.mockReset()
    vi.mocked(useReportVersions).mockReturnValue({ data: [
      { id: 'snapshot-2', task_id: 'task-1', version: 2, status: 'blocked', aggregate_score: 80, created_at: '2026-07-14T01:00:00Z' },
      { id: 'snapshot-1', task_id: 'task-1', version: 1, status: 'draft', aggregate_score: 90, created_at: '2026-07-14T00:00:00Z' },
    ], isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)
    vi.mocked(useReportVersion).mockImplementation((_taskId, version) => ({ data: snapshot(version ?? 2), isLoading: false, isError: false, error: null, refetch: vi.fn() }) as never)
    vi.mocked(useReportQuality).mockReturnValue({ data: evaluation, isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)
    vi.mocked(useConfirmReportSnapshot).mockReturnValue({ mutateAsync: confirm, isPending: false } as never)
  })

  it('shows exact snapshot content, warnings, sanitized preview, section links, and blocked confirmation', () => {
    const { container } = render(<MemoryRouter initialEntries={['/tasks/task-1/report']}><ReportOverviewView taskId="task-1" /><LocationProbe /></MemoryRouter>)

    expect(container.querySelector('.mo-report-workspace')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '报告审阅' }).closest('header')).toHaveClass(
      'mo-workbench-header',
    )
    expect(screen.getByRole('heading', { name: '报告审阅' }).closest('header')).toHaveAttribute(
      'data-atlas-code',
      'R-06',
    )
    expect(screen.getByRole('navigation', { name: '报告章节' })).toHaveClass(
      'mo-report-section-index',
    )
    expect(screen.getByRole('heading', { name: '结论预览' }).closest('section')).toHaveClass(
      'mo-report-preview',
    )
    expect(screen.getByRole('combobox', { name: '选择报告版本' })).toHaveDisplayValue(
      '版本 2 · 受阻',
    )
    expect(screen.getByText('受阻')).toBeInTheDocument()
    expect(screen.getByText('当前版本 2')).toBeInTheDocument()
    expect(screen.getByText('Pending recommendation remains visible.')).toBeInTheDocument()
    expect(screen.getByText('Paper version unclear.')).toBeInTheDocument()
    expect(screen.getByText('Evidence-backed conclusion.')).toBeInTheDocument()
    expect(document.querySelector('script')).toBeNull()
    expect(screen.getByRole('link', { name: /结论/ })).toHaveAttribute('href', '/tasks/task-1/report/conclusion?version=2')
    expect(screen.getByRole('button', { name: '确认报告版本 2' })).toBeDisabled()
  })

  it('refetches the exact selected snapshot and disables confirmation when quality belongs to another version', async () => {
    render(<MemoryRouter initialEntries={['/tasks/task-1/report']}><ReportOverviewView taskId="task-1" /><LocationProbe /></MemoryRouter>)

    await userEvent.selectOptions(screen.getByRole('combobox', { name: '选择报告版本' }), '1')
    await waitFor(() => expect(useReportVersion).toHaveBeenLastCalledWith('task-1', 1))
    expect(screen.getByTestId('location')).toHaveTextContent('/tasks/task-1/report?version=1')
    expect(screen.getByText(/没有匹配的质量评估/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '确认报告版本 1' })).toBeDisabled()
    expect(confirm).not.toHaveBeenCalled()
  })

  it('confirms the exact selected snapshot only when its matching quality gate passes', async () => {
    confirm.mockResolvedValue({ task_id: 'task-1', status: 'DONE' })
    vi.mocked(useReportVersion).mockImplementation((_taskId, version) => ({
      data: { ...snapshot(version ?? 2), status: 'draft' },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    }) as never)
    vi.mocked(useReportQuality).mockReturnValue({
      data: { ...evaluation, deterministic_gate_passed: true, blocking_issues: [] },
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never)
    render(<MemoryRouter initialEntries={['/tasks/task-1/report']}><ReportOverviewView taskId="task-1" /></MemoryRouter>)

    await userEvent.click(screen.getByRole('button', { name: '确认报告版本 2' }))

    await waitFor(() => expect(confirm).toHaveBeenCalledWith({
      taskId: 'task-1',
      snapshotVersion: 2,
    }))
  })
})
