import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  useReportEvidenceIndex,
  useRegenerateReportSection,
  useReportVersion,
  useReportVersions,
} from '@/api/reportV3'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import type { ReportSnapshot } from '@/types'
import { TaskReportSectionRoute } from '@/app/routes/TaskReportSectionRoute'

vi.mock('@/api/reportV3', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/reportV3')>()
  return { ...actual, useRegenerateReportSection: vi.fn(), useReportEvidenceIndex: vi.fn(), useReportVersion: vi.fn(), useReportVersions: vi.fn() }
})
vi.mock('@/lib/idempotencyKey', () => ({ createIdempotencyKey: vi.fn(() => 'section:gaps:uuid-1') }))

function snapshot(version: number): ReportSnapshot {
  return {
    id: `snapshot-${version}`, task_id: 'task-1', version, schema_version: '1.0', report_template: 'research_landscape', artifact_references: [],
    sections: [
      { key: 'conclusion', title: '结论', markdown: 'Conclusion content.', primary_artifact_type: 'decision_memo', claims: [], evidence_ids: [], warnings: [] },
      { key: 'gaps_and_contradictions', title: '缺口与矛盾', markdown: '<script>unsafe()</script>\n\n**Evidence conflict is unresolved.**', primary_artifact_type: 'evidence_map', claims: [{ id: 'claim-gap', claim: 'A contradiction remains open.', label: 'pending', confidence: 0.4, evidence_ids: ['ev-2'], requires_user_review: true }], evidence_ids: ['ev-2'], warnings: ['Review contradiction'] },
    ],
    markdown: 'Full report', pending_warnings: [], dependency_warnings: [], status: 'draft', quality_evaluation_id: `quality-${version}`,
    provenance: { renderer_name: 'renderer', renderer_version: '1', source_fingerprint: 'safe', generation_reason: 'workflow', model_profile_id: null },
    created_at: '2026-07-14T01:00:00Z', confirmed_at: null, supersedes_id: version > 1 ? `snapshot-${version - 1}` : null,
  }
}

const regenerate = vi.fn()

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{location.pathname}{location.search}</output>
}

function renderRoute(version = 2) {
  return render(
    <MemoryRouter initialEntries={[`/tasks/task-1/report/gaps_and_contradictions?version=${version}`]}>
      <Routes>
        <Route path="/tasks/:taskId/report/:sectionKey" element={<><TaskReportSectionRoute /><LocationProbe /></>} />
      </Routes>
    </MemoryRouter>,
  )
}

describe('ReportSectionReviewView', () => {
  beforeEach(() => {
    regenerate.mockReset()
    vi.mocked(createIdempotencyKey).mockClear()
    vi.mocked(useReportVersions).mockReturnValue({ data: [
      { id: 'snapshot-2', task_id: 'task-1', version: 2, status: 'draft', aggregate_score: 80, created_at: '2026-07-14T01:00:00Z' },
      { id: 'snapshot-1', task_id: 'task-1', version: 1, status: 'draft', aggregate_score: 75, created_at: '2026-07-14T00:00:00Z' },
    ], isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)
    vi.mocked(useReportVersion).mockImplementation((_taskId, version) => ({ data: snapshot(version ?? 2), isLoading: false, isError: false, error: null, refetch: vi.fn() }) as never)
    vi.mocked(useReportEvidenceIndex).mockReturnValue({ data: { items: [] }, isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)
    vi.mocked(useRegenerateReportSection).mockReturnValue({ mutateAsync: regenerate, isPending: false } as never)
  })

  it('takes section key from route params, sanitizes Markdown, and preserves claims/evidence', () => {
    renderRoute()

    expect(screen.getByRole('heading', { name: '缺口与矛盾', level: 1 })).toBeInTheDocument()
    expect(screen.getByText('Evidence conflict is unresolved.')).toBeInTheDocument()
    expect(document.querySelector('script')).toBeNull()
    expect(screen.getByText('A contradiction remains open.')).toBeInTheDocument()
    expect(screen.getByLabelText('论断标签：待确认')).toBeInTheDocument()
    const evidenceLinks = screen.getAllByRole('link', { name: '查看本节证据 1' })
    expect(evidenceLinks.some((link) => link.getAttribute('href') === '/tasks/task-1/evidence?reportVersion=2&section=gaps_and_contradictions&evidence=ev-2&claim=claim-gap')).toBe(true)
    expect(screen.queryByText('ev-2')).not.toBeInTheDocument()
    expect(screen.queryByText('Conclusion content.')).not.toBeInTheDocument()
  })

  it('reads an exact historical version from the report section query parameter', () => {
    renderRoute(1)

    expect(useReportVersion).toHaveBeenLastCalledWith('task-1', 1)
  })

  it('shows a retryable unavailable state when the exact evidence index cannot load', async () => {
    const refetch = vi.fn()
    vi.mocked(useReportEvidenceIndex).mockReturnValue({ data: undefined, isLoading: false, isError: true, error: new Error('index unavailable'), refetch } as never)
    renderRoute()

    expect(screen.getByText('本版证据索引暂不可用；证据关系尚未标示。')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '重试证据索引' }))
    expect(refetch).toHaveBeenCalled()
  })

  it('refetches exact versions and selects the new snapshot returned by section regeneration', async () => {
    regenerate.mockResolvedValue({ artifact: { artifact_type: 'evidence_map' }, snapshot: { version: 3 }, evaluation: {}, feedback_id: 'feedback-1' })
    renderRoute()

    await userEvent.selectOptions(screen.getByRole('combobox', { name: '选择报告版本' }), '1')
    await waitFor(() => expect(useReportVersion).toHaveBeenLastCalledWith('task-1', 1))
    expect(screen.getByRole('button', { name: '定向再生成本节' })).toBeDisabled()
    expect(screen.getByText(/历史版本仅供阅读/)).toBeInTheDocument()

    await userEvent.selectOptions(screen.getByRole('combobox', { name: '选择报告版本' }), '2')
    await userEvent.click(screen.getByRole('button', { name: '定向再生成本节' }))
    const dialog = screen.getByRole('dialog', { name: '定向再生成缺口与矛盾' })
    expect(within(dialog).getByText(/创建新报告版本/)).toBeInTheDocument()
    await userEvent.click(within(dialog).getByRole('button', { name: '准确性' }))
    await userEvent.type(within(dialog).getByRole('textbox', { name: '本节反馈' }), '补充矛盾来源与处理建议。')
    await userEvent.click(within(dialog).getByRole('button', { name: '创建新版本' }))

    await waitFor(() => expect(regenerate).toHaveBeenCalledWith({
      taskId: 'task-1', sectionKey: 'gaps_and_contradictions',
      payload: { base_version: 2, feedback: '补充矛盾来源与处理建议。', feedback_category: 'accuracy', idempotency_key: 'section:gaps:uuid-1' },
    }))
    expect(createIdempotencyKey).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/tasks/task-1/report/gaps_and_contradictions?version=3'))
  })
})
