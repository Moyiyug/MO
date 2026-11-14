import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, MemoryRouter, Route, RouterProvider, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  createRegenerationPlan, approveRegenerationPlan,
  useReportEvidenceIndex,
  useRegenerateReportSection,
  useReportVersion,
  useReportVersions,
} from '@/api/reportV3'
import { useRegenerationUiStore } from '@/stores/regenerationUiStore'
import { MOError } from '@/api/client'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import type { ReportSnapshot } from '@/types'
import { TaskReportSectionRoute } from '@/app/routes/TaskReportSectionRoute'

vi.mock('@/api/reportV3', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/reportV3')>()
  return { ...actual, createRegenerationPlan: vi.fn(), approveRegenerationPlan: vi.fn(), useRegenerateReportSection: vi.fn(), useReportEvidenceIndex: vi.fn(), useReportVersion: vi.fn(), useReportVersions: vi.fn() }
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

const plan = { id: 'plan-1', task_id: 'task-1', base_snapshot_version: 2, target_kind: 'section', target_key: 'gaps_and_contradictions', fingerprint: 'fingerprint-1', status: 'proposed', rewrite_sections: ['gaps_and_contradictions'], revalidate_sections: [], reuse_sections: ['conclusion'], artifact_types_to_rebuild: ['evidence_map'], proposed_budget: { max_logical_calls: 16, max_transport_attempts: 32, max_wall_seconds: 360 } }
const regenerate = vi.fn()

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{location.pathname}{location.search}</output>
}

function renderRoute(version = 2) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}><MemoryRouter initialEntries={[`/tasks/task-1/report/gaps_and_contradictions?version=${version}`]}>
      <Routes>
        <Route path="/tasks/:taskId/report/:sectionKey" element={<><TaskReportSectionRoute /><LocationProbe /></>} />
      </Routes>
    </MemoryRouter></QueryClientProvider>,
  )
}

describe('ReportSectionReviewView', () => {
  beforeEach(() => {
    useRegenerationUiStore.setState({ drafts: {} })
    vi.mocked(createRegenerationPlan).mockReset().mockResolvedValue(plan as never)
    vi.mocked(approveRegenerationPlan).mockReset().mockResolvedValue({ ...plan, status: 'approved' } as never)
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
    await userEvent.selectOptions(within(dialog).getByRole('combobox', { name: '修改重点' }), 'accuracy')
    await userEvent.type(within(dialog).getByRole('textbox', { name: '再生成反馈' }), '补充矛盾来源与处理建议。')
    await userEvent.click(within(dialog).getByRole('button', { name: '预览再生成计划' }))
    await waitFor(() => expect(createRegenerationPlan).toHaveBeenCalledWith('task-1', { base_version: 2, target_kind: 'section', target_key: 'gaps_and_contradictions', feedback: '补充矛盾来源与处理建议。', feedback_category: 'accuracy', idempotency_key: 'section:gaps:uuid-1:preview' }))
    expect(regenerate).not.toHaveBeenCalled()
    await userEvent.click(await within(dialog).findByRole('button', { name: '批准再生成计划' }))
    expect(regenerate).not.toHaveBeenCalled()
    await waitFor(() => expect(within(dialog).getByRole('button', { name: '执行再生成' })).toBeEnabled())
    await userEvent.click(within(dialog).getByRole('button', { name: '执行再生成' }))

    await waitFor(() => expect(regenerate).toHaveBeenCalledWith({
      taskId: 'task-1', sectionKey: 'gaps_and_contradictions',
      payload: { base_version: 2, feedback: '补充矛盾来源与处理建议。', feedback_category: 'accuracy', idempotency_key: 'section:gaps:uuid-1', approved_regeneration_plan_id: 'plan-1', expected_plan_fingerprint: 'fingerprint-1' },
    }))
    expect(createIdempotencyKey).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/tasks/task-1/report/gaps_and_contradictions?version=3'))
  })

  it('retains unknown section identity across unmount and resumes on its historical base', async () => {
    useRegenerationUiStore.setState({ drafts: {} })
    vi.mocked(createRegenerationPlan).mockResolvedValue(plan as never)
    vi.mocked(approveRegenerationPlan).mockResolvedValue({ ...plan, status: 'approved' } as never)
    let reject!: (error: Error) => void
    regenerate.mockReset().mockImplementationOnce(() => new Promise((_resolve, fail) => { reject = fail }))
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    const view = () => <QueryClientProvider client={queryClient}><MemoryRouter initialEntries={['/tasks/task-1/report/gaps_and_contradictions?version=2']}><Routes><Route path="/tasks/:taskId/report/:sectionKey" element={<><TaskReportSectionRoute /><LocationProbe /></>} /></Routes></MemoryRouter></QueryClientProvider>
    const first = render(view())
    await userEvent.click(screen.getByRole('button', { name: '定向再生成本节' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Keep the evidence limits.')
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await waitFor(() => expect(screen.getByRole('button', { name: '执行再生成' })).toBeEnabled())
    await userEvent.click(screen.getByRole('button', { name: '执行再生成' }))
    const original = regenerate.mock.calls[0][0]
    await userEvent.click(screen.getByRole('button', { name: '关闭并保留反馈' }))
    first.unmount()
    await act(async () => reject(new MOError(0, 'NETWORK_ERROR', 'lost')))
    vi.mocked(useReportVersions).mockReturnValue({ data: [{ version: 3 }, { version: 2 }], isLoading: false, isError: false } as never)
    regenerate.mockResolvedValue({ artifact: { version: 3 }, snapshot: { version: 3 } })
    render(view())
    await userEvent.click(screen.getByRole('button', { name: '继续本次再生成' }))
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toHaveValue('Keep the evidence limits.')
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: '核对本次执行结果' }))
    await waitFor(() => expect(regenerate).toHaveBeenCalledTimes(2))
    expect(regenerate.mock.calls[1][0]).toEqual(original)
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('?version=3'))
  })


  it('rebases a definitive conflict with both report counters and keeps feedback for explicit fresh approval', async () => {
    regenerate.mockRejectedValueOnce(new MOError(409, 'VERSION_CONFLICT', 'Changed'))
    vi.mocked(useReportVersions).mockReturnValue({ data: [{ version: 2 }, { version: 1 }], isLoading: false, isError: false, refetch: async () => ({ data: [{ version: 3 }, { version: 2 }], isError: false }) } as never)
    renderRoute()
    await userEvent.click(screen.getByRole('button', { name: '定向再生成本节' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Keep qualification.')
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await waitFor(() => expect(screen.getByRole('button', { name: '执行再生成' })).toBeEnabled())
    await userEvent.click(screen.getByRole('button', { name: '执行再生成' }))
    await userEvent.click(await screen.findByRole('button', { name: '核对最新版本并保留反馈' }))
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toHaveValue('Keep qualification.')
    expect(regenerate).toHaveBeenCalledTimes(1)
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await waitFor(() => expect(createRegenerationPlan).toHaveBeenLastCalledWith('task-1', expect.objectContaining({ base_version: 3, target_kind: 'section', target_key: 'gaps_and_contradictions', feedback: 'Keep qualification.' })))
    expect(useRegenerationUiStore.getState().drafts['task-1:section:gaps_and_contradictions'].baseVersion).toBe(3)
    expect(regenerate).toHaveBeenCalledTimes(1)
  })

  it('does not navigate or clear another section draft when a prior section completes after route departure', async () => {
    let resolve!: (value: unknown) => void
    regenerate.mockImplementationOnce(() => new Promise((done) => { resolve = done }))
    const router = createMemoryRouter([{ path: '/tasks/:taskId/report/:sectionKey', element: <><TaskReportSectionRoute /><LocationProbe /></> }, { path: '/basis', element: <p>Basis page</p> }], { initialEntries: ['/tasks/task-1/report/gaps_and_contradictions?version=2'] })
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    render(<QueryClientProvider client={client}><RouterProvider router={router} /></QueryClientProvider>)
    await userEvent.click(screen.getByRole('button', { name: '定向再生成本节' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'First section input')
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await waitFor(() => expect(screen.getByRole('button', { name: '执行再生成' })).toBeEnabled())
    await userEvent.click(screen.getByRole('button', { name: '执行再生成' }))
    await userEvent.click(screen.getByRole('button', { name: '关闭并保留反馈' }))
    await act(async () => { await router.navigate('/basis'); await router.navigate('/tasks/task-1/report/conclusion?version=2') })
    await userEvent.click(screen.getByRole('button', { name: '定向再生成本节' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Second section input')
    await act(async () => resolve({ artifact: { version: 3 }, snapshot: { version: 3 } }))
    expect(screen.getByTestId('location')).toHaveTextContent('/report/conclusion?version=2')
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toHaveValue('Second section input')
    expect(useRegenerationUiStore.getState().drafts['task-1:section:gaps_and_contradictions'].resultKey).toBeTruthy()
    expect(useRegenerationUiStore.getState().drafts['task-1:section:conclusion'].feedback).toBe('Second section input')
  })
  it('does not navigate away from another page when a read-latest request completes late', async () => {
    let resolve!: (value: unknown) => void
    const latest = new Promise((done) => { resolve = done })
    vi.mocked(useReportVersions).mockReturnValue({ data: [{ version: 2 }, { version: 1 }], isLoading: false, isError: false, refetch: () => latest } as never)
    regenerate.mockRejectedValueOnce(new MOError(409, 'VERSION_CONFLICT', 'Changed'))
    const router = createMemoryRouter([{ path: '/tasks/:taskId/report/:sectionKey', element: <><TaskReportSectionRoute /><LocationProbe /></> }, { path: '/basis', element: <><p>Basis page</p><LocationProbe /></> }], { initialEntries: ['/tasks/task-1/report/gaps_and_contradictions?version=2'] })
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}><RouterProvider router={router} /></QueryClientProvider>)
    await userEvent.click(screen.getByRole('button', { name: '定向再生成本节' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Keep boundaries')
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await waitFor(() => expect(screen.getByRole('button', { name: '执行再生成' })).toBeEnabled())
    await userEvent.click(screen.getByRole('button', { name: '执行再生成' }))
    await userEvent.click(await screen.findByRole('button', { name: '核对最新版本并保留反馈' }))
    await userEvent.click(screen.getByRole('button', { name: '关闭并保留反馈' }))
    await act(async () => { await router.navigate('/basis') })
    await act(async () => resolve({ data: [{ version: 3 }], isError: false }))
    expect(screen.getByTestId('location')).toHaveTextContent(/^\/basis$/)
    expect(screen.getByText('Basis page')).toBeInTheDocument()
    const draft = useRegenerationUiStore.getState().drafts['task-1:section:gaps_and_contradictions']
    expect(draft.feedback).toBe('Keep boundaries')
    expect(draft.baseVersion).toBe(3)
    expect(draft.reportVersion).toBe(3)
  })

})
