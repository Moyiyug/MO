import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, Link, MemoryRouter, Route, RouterProvider, Routes, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  fetchArtifact,
  useArtifact,
  useArtifactIndex,
  useArtifactVersions,
  useRegenerateArtifact,
} from '@/api/artifacts'
import { GlobalShell } from '@/app/layouts/GlobalShell'
import { BasisView } from '@/features/basis/BasisView'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
import { MOError } from '@/api/client'
import { useRegenerationUiStore } from '@/stores/regenerationUiStore'
import { createRegenerationPlan, approveRegenerationPlan } from '@/api/reportV3'
import {
  ARTIFACT_TYPES,
  type ArtifactSummary,
  type ArtifactType,
  type ResearchArtifact,
} from '@/types'

import { ResearchArtifactsView } from './ResearchArtifactsView'

vi.mock('@/api/artifacts', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/artifacts')>()
  return {
    ...actual,
    fetchArtifact: vi.fn(),
    useArtifact: vi.fn(),
    useArtifactIndex: vi.fn(),
    useArtifactVersions: vi.fn(),
    useRegenerateArtifact: vi.fn(),
  }
})

vi.mock('@/api/repos', () => ({ useRepoCards: () => ({ data: [], isLoading: false, isError: false }) }))
vi.mock('@/api/evidence', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/evidence')>(),
  useEvidence: () => ({ data: [{ id: 'ev-1', task_id: 'task-1', source_type: 'repo_file', source_uri: 'repo://fixture', quote_or_summary: 'Verified source', strength: 'strong', used_by: [] }], isLoading: false, isError: false }),
}))
vi.mock('@/features/evidence/useEvidenceRelationships', () => ({ useEvidenceRelationships: () => ({ relationships: {}, isLoading: false, hasError: false }) }))

vi.mock('@/lib/idempotencyKey', () => ({
  createIdempotencyKey: vi.fn(() => 'artifact-regenerate:uuid-1'),
}))
vi.mock('@/api/reportV3', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/reportV3')>(),
  useReportEvidenceIndex: () => ({ data: undefined, isLoading: false, isError: false }),
  useReportVersions: () => ({ data: [{ version: 7 }], isError: false, isLoading: false, refetch: async () => ({ data: [{ version: 8 }], isError: false }) }),
  createRegenerationPlan: vi.fn(),
  approveRegenerationPlan: vi.fn(),
}))

const previewPlan = {
  id: 'plan-1', task_id: 'task-1', base_snapshot_version: 7, target_kind: 'artifact' as const,
  target_key: 'research_brief', fingerprint: 'fingerprint-1', status: 'proposed' as const,
  rewrite_sections: ['conclusion'], revalidate_sections: [], reuse_sections: [],
  artifact_types_to_rebuild: ['research_brief'], proposed_budget: { max_logical_calls: 26, max_transport_attempts: 52, max_wall_seconds: 1200 },
}

const payloads: Record<ArtifactType, unknown> = {
  research_brief: {
    research_question: 'Which method should we prototype?',
    objectives: ['Compare supported approaches'],
    scope: ['Public repositories'],
    assumptions: ['Documentation is current'],
    constraints: ['Offline evaluation'],
    inclusion_criteria: ['Has implementation'],
    exclusion_criteria: ['Archived'],
    success_criteria: ['Evidence-backed recommendation'],
    unknowns: ['Serving cost'],
  },
  research_landscape: {
    method_families: [{ id: 'family-1', name: 'Retrieval', description: 'Retrieval methods' }],
    entities: [{ id: 'repo-1', entity_type: 'repository', name: 'Example repository', summary: 'Reference implementation', evidence_ids: ['ev-1'] }],
    relationships: [{ source_id: 'repo-1', target_id: 'family-1', relationship: 'implements', evidence_ids: ['ev-1'] }],
    field_gaps: ['No shared benchmark'],
    source_coverage: { repository_count: 1, paper_count: 0, web_count: 0, approach_count: 1, notes: [] },
  },
  evidence_map: {
    claim_evidence_links: [{ claim_id: 'claim-1', evidence_ids: ['ev-1'] }],
    contradictions: [{ topic: 'Performance', left: { summary: 'Fast', evidence_ids: ['ev-1'] }, right: { summary: 'Slow', evidence_ids: ['ev-2'] }, resolution_status: 'unresolved' }],
    coverage_gaps: [{ topic: 'Cost', reason: 'No measurements', required_evidence: ['run log'] }],
    source_strength_summary: { strong: 1, medium: 0, weak: 1, notes: ['One weak source'] },
    unresolved_questions: ['What is the serving cost?'],
  },
  method_assessment: {
    methods: [{ method_id: 'method-1', name: 'Method one', conceptual_contribution: 'Contribution', empirical_support: 'Limited', implementation_maturity: 'Prototype', reproducibility: 'Static assessment', transferability: 'Unknown', limitations: ['Small benchmark'], comparison_evidence: [{ criterion: 'Quality', assessment: 'Promising', evidence_ids: ['ev-1'] }] }],
  },
  experiment_plan: {
    hypotheses: [{ id: 'hypothesis-1', statement: 'Method one improves quality', rationale: 'Prior evidence', evidence_ids: ['ev-1'], falsification_criteria: ['No improvement'] }],
    baselines: ['Baseline'],
    variables: { independent: ['method'], dependent: ['quality'], controlled: ['data'] },
    datasets: ['Fixture dataset'],
    metrics: ['Accuracy'],
    ablations: ['Without retrieval'],
    resource_requirements: ['CPU'],
    falsification_criteria: ['No measurable gain'],
    expected_outputs: ['Comparison table'],
    execution_risks: ['Dataset shift'],
  },
  decision_memo: {
    decision_scope: 'Prototype selection',
    recommendations: [{ scenario: 'Offline prototype', recommendation: 'Use method one', rationale: 'Best supported option', evidence_ids: ['ev-1'], requires_user_review: true }],
    alternatives: [{ name: 'Method two', tradeoffs: ['Less evidence'], evidence_ids: [] }],
    decision_triggers: [{ condition: 'Cost exceeds budget', action: 'Re-evaluate' }],
    limitations: ['No run log'],
    required_next_checks: ['Run bounded benchmark'],
    confidence_statement: 'Medium confidence',
  },
}

function makeArtifact(type: ArtifactType, version = 1): ResearchArtifact {
  return {
    id: `${type}-${version}`,
    task_id: 'task-1',
    artifact_type: type,
    version,
    schema_version: '1.0',
    payload: payloads[type],
    claims: [{
      id: 'claim-1',
      claim: 'The implementation is documented.',
      label: 'fact',
      confidence: 0.8,
      evidence_ids: ['ev-1'],
      requires_user_review: false,
    }],
    evidence_ids: ['ev-1'],
    provenance: {
      builder_name: 'fixture_builder',
      builder_version: '1',
      authoring_source: 'deterministic_builder',
      plan_version: 1,
      input_artifact_versions: {},
      input_evidence_ids: ['ev-1'],
      source_fingerprint: 'fingerprint-safe',
      model_profile_id: null,
      generation_reason: 'workflow',
      warnings: ['Review pending fields'],
    },
    created_at: '2026-07-14T00:00:00Z',
    supersedes_id: version > 1 ? `${type}-${version - 1}` : null,
  } as ResearchArtifact
}

function summary(type: ArtifactType): ArtifactSummary {
  return {
    artifact_type: type,
    artifact_id: `${type}-1`,
    version: 1,
    created_at: '2026-07-14T00:00:00Z',
    available_versions: [1],
    provenance: null,
    evidence_coverage: { referenced_count: 1, resolved_count: 1, missing_count: 0 },
    blocker_count: type === 'evidence_map' ? 1 : 0,
    current_snapshot_reference: null,
  }
}

const regenerate = vi.fn()
let latestBriefVersion = 1

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{location.pathname}{location.search}</output>
}

function renderView(initialEntry = '/tasks/task-1/artifacts') {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <ResearchArtifactsView taskId="task-1" />
        <LocationProbe />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('ResearchArtifactsView', () => {

  it.each([[422, 'VALIDATION_ERROR'], [409, 'VERSION_CONFLICT']] as const)('keeps accepted execution locked through needs-review409, later %s rejection and route return until exact replay completes', async (status, code) => {
    regenerate.mockRejectedValueOnce(new MOError(0, 'transport_timeout', 'private'))
      .mockRejectedValueOnce(new MOError(409, 'GENERATION_NEEDS_REVIEW', 'prior generation did not complete'))
      .mockRejectedValueOnce(new MOError(status, code, 'reconciliation rejected'))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    render(<QueryClientProvider client={client}><MemoryRouter initialEntries={['/tasks/task-1/artifacts?artifact=research_brief&version=1']}>
      <Routes><Route element={<GlobalShell />}><Route path="/tasks/task-1/artifacts" element={<ResearchArtifactsView taskId="task-1" />} /><Route path="/tasks/task-1/evidence" element={<Link to="/tasks/task-1/artifacts?artifact=research_brief&version=1">返回产物</Link>} /></Route></Routes><LocationProbe />
    </MemoryRouter></QueryClientProvider>)
    await userEvent.click(screen.getByRole('button', { name: '定向再生成' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Accepted work must remain bound')
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '执行再生成' }))
    const original = structuredClone(regenerate.mock.calls[0][0])
    expect(original.payload).toMatchObject({ approved_regeneration_plan_id: 'plan-1', expected_plan_fingerprint: 'fingerprint-1' })
    await userEvent.click(await screen.findByRole('button', { name: '核对本次执行结果' }))
    await waitFor(() => expect(regenerate).toHaveBeenCalledTimes(2))
    expect(regenerate.mock.calls[1][0]).toEqual(original)
    expect(screen.queryByRole('button', { name: '核对最新版本并保留反馈' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '放弃本次反馈' })).toBeDisabled()
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: '修改反馈并重新预览' })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '关闭并保留反馈' }))
    await userEvent.click(screen.getByRole('link', { name: '证据' }))
    latestBriefVersion = 2
    await userEvent.click(screen.getByRole('link', { name: '返回产物' }))
    await userEvent.click(screen.getByRole('button', { name: '继续本次再生成' }))
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toHaveValue('Accepted work must remain bound')
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '放弃本次反馈' })).toBeDisabled()
    expect(screen.getByRole('button', { name: '执行再生成' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: '预览再生成计划' })).not.toBeInTheDocument()
    expect(createRegenerationPlan).toHaveBeenCalledTimes(1)
    expect(approveRegenerationPlan).toHaveBeenCalledTimes(1)
    expect(createIdempotencyKey).toHaveBeenCalledTimes(1)
    expect(regenerate).toHaveBeenCalledTimes(2)
    await userEvent.click(screen.getByRole('button', { name: '核对本次执行结果' }))
    await waitFor(() => expect(regenerate).toHaveBeenCalledTimes(3))
    expect(screen.getByRole('button', { name: '放弃本次反馈' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: '核对最新版本并保留反馈' })).not.toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toBeDisabled()
    expect(regenerate.mock.calls[2][0]).toEqual(original)
    regenerate.mockResolvedValueOnce({ artifact: makeArtifact('research_brief', 2), snapshot: { version: 8 } })
    await userEvent.click(screen.getByRole('button', { name: '核对本次执行结果' }))
    await waitFor(() => expect(regenerate).toHaveBeenCalledTimes(4))
    expect(regenerate.mock.calls[3][0]).toEqual(original)
    await waitFor(() => {
      expect(screen.getByTestId('location')).toHaveTextContent('version=2')
      expect(useRegenerationUiStore.getState().drafts).toEqual({})
    })
  })

  it('allows rebase after an initial definitive version conflict without starting another execution', async () => {
    regenerate.mockRejectedValueOnce(new MOError(409, 'VERSION_CONFLICT', 'stale base'))
    vi.mocked(fetchArtifact).mockResolvedValueOnce(makeArtifact('research_brief', 2))
    renderView()
    await userEvent.click(screen.getByRole('button', { name: '定向再生成' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Keep this feedback after rebase')
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '执行再生成' }))
    expect(await screen.findByText('版本冲突')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '核对最新版本并保留反馈' }))
    await waitFor(() => expect(screen.getByRole('textbox', { name: '再生成反馈' })).toBeEnabled())
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toHaveValue('Keep this feedback after rebase')
    expect(createRegenerationPlan).toHaveBeenCalledTimes(1)
    expect(regenerate).toHaveBeenCalledTimes(1)
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await waitFor(() => expect(createRegenerationPlan).toHaveBeenCalledTimes(2))
    expect(vi.mocked(createRegenerationPlan).mock.calls[1][1]).toMatchObject({ base_version: 8, artifact_base_version: 2, feedback: 'Keep this feedback after rebase' })
    expect(regenerate).toHaveBeenCalledTimes(1)
  })

  it('releases the actual repository portal and hidden focus target on basis Back, restoring selection on Forward', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const router = createMemoryRouter([{ element: <GlobalShell />, children: [{ path: '/tasks/task-1/basis', element: <BasisView taskId="task-1" /> }] }], { initialEntries: ['/tasks/task-1/basis?tab=evidence&artifact=research_landscape'] })
    const { container } = render(<QueryClientProvider client={client}><RouterProvider router={router} /></QueryClientProvider>)
    await userEvent.click(screen.getByRole('link', { name: '科研产物' }))
    const trigger = screen.getByRole('button', { name: '查看仓库 Example repository' })
    await userEvent.click(trigger)
    const dialog = screen.getByRole('dialog', { name: '仓库详情' })
    expect(document.body).toContainElement(dialog)
    expect(container).not.toContainElement(dialog)
    expect(document.body.style.overflow).toBe('hidden')
    await waitFor(() => expect(within(dialog).getByRole('button', { name: '关闭' })).toHaveFocus())
    const focus = vi.spyOn(trigger, 'focus')
    await act(async () => { await router.navigate(-1) })
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(document.body.style.overflow).not.toBe('hidden')
    expect(focus).not.toHaveBeenCalled()
    expect(trigger).not.toBeVisible()
    const search = screen.getByRole('searchbox', { name: '搜索证据' })
    await userEvent.type(search, 'Verified')
    expect(search).toHaveValue('Verified')
    expect(search).toHaveFocus()
    await act(async () => { await router.navigate(1) })
    expect(screen.getByRole('dialog', { name: '仓库详情' })).toBeInTheDocument()
    expect(document.body.style.overflow).toBe('hidden')
    await userEvent.click(screen.getByRole('button', { name: '关闭' }))
    expect(document.body.style.overflow).not.toBe('hidden')
    expect(search).not.toHaveFocus()
    await userEvent.click(trigger)
    await userEvent.click(screen.getByRole('button', { name: '关闭' }))
    expect(trigger).toHaveFocus()
    focus.mockRestore()
  })

  it.each(['lost', 'success'] as const)('retains a pending operation across a real route unmount and late %s', async (outcome) => {
    let settle!: (value: unknown) => void
    let reject!: (error: unknown) => void
    regenerate.mockImplementation(() => new Promise((resolve, fail) => { settle = resolve; reject = fail }))
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    render(<QueryClientProvider client={client}><MemoryRouter initialEntries={['/tasks/task-1/artifacts?artifact=research_brief&version=1']}>
      <Routes><Route path="/tasks/task-1/artifacts" element={<ResearchArtifactsView taskId="task-1" />} /><Route path="/tasks/task-1/evidence" element={<Link to="/tasks/task-1/artifacts?artifact=research_brief&version=1">返回产物</Link>} /></Routes><LocationProbe />
    </MemoryRouter></QueryClientProvider>)
    await userEvent.click(screen.getByRole('button', { name: '定向再生成' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Cross-route request')
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '执行再生成' }))
    expect(screen.getByRole('button', { name: '关闭并保留反馈' })).toBeEnabled()
    await userEvent.click(screen.getByRole('button', { name: '关闭并保留反馈' }))
    await userEvent.click(screen.getByRole('link', { name: '证据' }))
    const result = { artifact: makeArtifact('research_brief', 2), snapshot: { version: 8 } }
    if (outcome === 'success') {
      await userEvent.click(screen.getByRole('link', { name: '返回产物' }))
      await userEvent.click(screen.getByRole('button', { name: '继续本次再生成' }))
      expect(screen.getByRole('button', { name: '执行再生成' })).toBeDisabled()
      expect(screen.getByRole('textbox', { name: '再生成反馈' })).toBeDisabled()
      expect(regenerate).toHaveBeenCalledTimes(1)
      await userEvent.click(screen.getByRole('button', { name: '关闭并保留反馈' }))
      await userEvent.click(screen.getByRole('link', { name: '证据' }))
    }
    latestBriefVersion = 2
    await act(async () => { if (outcome === 'lost') reject(new MOError(0, 'transport_timeout', 'private')); else settle(result) })
    expect(screen.getByTestId('location')).toHaveTextContent('/tasks/task-1/evidence')
    await userEvent.click(screen.getByRole('link', { name: '返回产物' }))
    await userEvent.click(screen.getByRole('button', { name: '继续本次再生成' }))
    if (outcome === 'lost') {
      expect(screen.getByRole('textbox', { name: '再生成反馈' })).toHaveValue('Cross-route request')
      const original = structuredClone(regenerate.mock.calls[0][0])
      regenerate.mockResolvedValueOnce(result)
      await userEvent.click(screen.getByRole('button', { name: '核对本次执行结果' }))
      await waitFor(() => expect(regenerate).toHaveBeenCalledTimes(2))
      expect(regenerate.mock.calls[1][0]).toEqual(original)
    } else {
      expect(screen.getByText('新版本已生成')).toBeInTheDocument()
      await userEvent.click(screen.getByRole('button', { name: '查看新版本' }))
      expect(regenerate).toHaveBeenCalledTimes(1)
    }
    expect(screen.getByTestId('location')).toHaveTextContent('version=2')
  })

  it('does not navigate or clear a different target draft when an earlier request finishes late', async () => {
    let settle!: (value: unknown) => void
    regenerate.mockImplementation(() => new Promise((resolve) => { settle = resolve }))
    renderView()
    await userEvent.click(screen.getByRole('button', { name: '定向再生成' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Earlier brief')
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '执行再生成' }))
    await userEvent.click(screen.getByRole('button', { name: '关闭并保留反馈' }))
    await userEvent.click(screen.getByRole('button', { name: /方法评估/ }))
    await userEvent.click(screen.getByRole('button', { name: '定向再生成' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Newer method input')
    await act(async () => settle({ artifact: makeArtifact('research_brief', 2), snapshot: { version: 8 } }))
    expect(screen.getByRole('dialog', { name: '定向再生成方法评估' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toHaveValue('Newer method input')
    expect(screen.getByTestId('location')).toHaveTextContent('artifact=method_assessment')
    expect(screen.getByTestId('location')).not.toHaveTextContent('version=2')
  })
  beforeEach(() => {
    useRegenerationUiStore.setState({ drafts: {} })
    regenerate.mockReset()
    vi.mocked(createRegenerationPlan).mockReset().mockResolvedValue(previewPlan as never)
    vi.mocked(approveRegenerationPlan).mockReset().mockResolvedValue({ ...previewPlan, status: 'approved' } as never)
    latestBriefVersion = 1
    vi.mocked(createIdempotencyKey).mockClear()
    vi.mocked(useArtifactIndex).mockImplementation(() => ({
      data: ARTIFACT_TYPES.map((type) => type === 'research_brief'
        ? { ...summary(type), version: latestBriefVersion, artifact_id: `research_brief-${latestBriefVersion}`, available_versions: Array.from({ length: latestBriefVersion }, (_, index) => index + 1) }
        : summary(type)),
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    }) as never)
    vi.mocked(useArtifact).mockImplementation((_taskId, type, version) => ({
      data: makeArtifact(type ?? 'research_brief', version ?? (type === 'research_brief' || !type ? latestBriefVersion : 1)),
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    }) as never)
    vi.mocked(useArtifactVersions).mockImplementation((_taskId, type) => ({
      data: type === 'research_brief' || !type
        ? Array.from({ length: latestBriefVersion }, (_, index) => ({ ...summary('research_brief'), version: latestBriefVersion - index }))
        : [summary(type)],
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    }) as never)
    vi.mocked(useRegenerateArtifact).mockReturnValue({ mutateAsync: regenerate, isPending: false } as never)
  })

  it('renders all indexed artifact types with claims and canonical evidence links', async () => {
    const { container } = renderView()

    expect(container.querySelector('.mo-artifact-workspace')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '研究产物' }).closest('header')).toHaveClass(
      'mo-workbench-header',
    )
    expect(screen.getByRole('heading', { name: '研究产物' }).closest('header')).toHaveAttribute(
      'data-atlas-code',
      'A-03',
    )
    expect(screen.getByRole('navigation', { name: '研究产物索引' })).toHaveClass(
      'mo-artifact-index',
    )

    for (const label of ['研究简报', '研究全景', '证据图谱', '方法评估', '实验计划', '决策备忘']) {
      expect(screen.getByRole('button', { name: new RegExp(label) })).toBeInTheDocument()
    }
    expect(screen.getByLabelText('论断标签：事实')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'ev-1' })).toHaveAttribute(
      'href',
      '/tasks/task-1/evidence?evidence=ev-1',
    )

    await userEvent.click(screen.getByRole('button', { name: /证据图谱/ }))
    expect(screen.getByText('Performance')).toBeInTheDocument()
    expect(screen.getByText('No measurements')).toBeInTheDocument()
    expect(screen.getByText('What is the serving cost?')).toBeInTheDocument()
  })

  it.each([
    ['research_brief', 'Serving cost'],
    ['research_landscape', 'No shared benchmark'],
    ['evidence_map', 'No measurements'],
    ['method_assessment', 'Small benchmark'],
    ['experiment_plan', 'No measurable gain'],
    ['decision_memo', 'Run bounded benchmark'],
  ] as const)('renders the required uncertainty surface for %s', (artifactType, expectedText) => {
    renderView(`/tasks/task-1/artifacts?artifact=${artifactType}`)
    expect(screen.getByText(expectedText)).toBeInTheDocument()
  })

  it('creates a new version with nonblank feedback and one idempotency key, then selects it', async () => {
    vi.mocked(createIdempotencyKey)
      .mockReturnValueOnce('artifact-regenerate:uuid-1')
      .mockReturnValueOnce('artifact-regenerate:uuid-2')
    regenerate.mockImplementation(async () => {
      latestBriefVersion = 2
      return {
      artifact: makeArtifact('research_brief', 2),
      snapshot: { id: 'snapshot-2', task_id: 'task-1', version: 2, status: 'draft', aggregate_score: null, created_at: '2026-07-14T01:00:00Z' },
      evaluation: { id: 'quality-2', snapshot_id: 'snapshot-2', evaluator_version: '1', aggregate_score: 0.8, is_blocked: false, blocking_issue_codes: [] },
      feedback_id: 'feedback-1',
      }
    })
    renderView()

    await userEvent.click(screen.getByRole('button', { name: '定向再生成' }))
    const dialog = screen.getByRole('dialog', { name: '定向再生成研究简报' })
    expect(within(dialog).getByText(/现有版本、反馈与历史会保留/)).toBeInTheDocument()
    const submit = within(dialog).getByRole('button', { name: '预览再生成计划' })
    expect(submit).toBeDisabled()

    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), '补充缺失的基准数据。')
    await userEvent.click(submit)

    await waitFor(() => expect(createRegenerationPlan).toHaveBeenCalledWith('task-1', expect.objectContaining({ base_version: 7, artifact_base_version: 1, target_kind: 'artifact', target_key: 'research_brief' })))
    expect(regenerate).not.toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: '批准再生成计划' }))
    expect(regenerate).not.toHaveBeenCalled()
    await userEvent.click(await screen.findByRole('button', { name: '执行再生成' }))

    await waitFor(() => expect(regenerate).toHaveBeenCalledTimes(1))
    expect(regenerate).toHaveBeenCalledWith({
      taskId: 'task-1',
      artifactType: 'research_brief',
      payload: {
        base_version: 1,
        feedback: '补充缺失的基准数据。',
        idempotency_key: 'artifact-regenerate:uuid-1',
        approved_regeneration_plan_id: 'plan-1',
        expected_plan_fingerprint: 'fingerprint-1',
      },
    })
    expect(createIdempotencyKey).toHaveBeenCalledTimes(1)
    await waitFor(() =>
      expect(screen.getByTestId('location')).toHaveTextContent(
        '/tasks/task-1/artifacts?artifact=research_brief&version=2',
      ),
    )

    await userEvent.click(screen.getByRole('button', { name: '定向再生成' }))
    const nextDialog = screen.getByRole('dialog', { name: '定向再生成研究简报' })
    const nextFeedback = within(nextDialog).getByRole('textbox', { name: '再生成反馈' })
    expect(nextFeedback).toHaveValue('')
    await userEvent.type(nextFeedback, '补充缺失的基准数据。')
    await userEvent.click(within(nextDialog).getByRole('button', { name: '预览再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '执行再生成' }))

    await waitFor(() => expect(regenerate).toHaveBeenCalledTimes(2))
    expect(regenerate.mock.calls[1][0].payload).toMatchObject({
      base_version: 2,
      idempotency_key: 'artifact-regenerate:uuid-2',
    })
    expect(createIdempotencyKey).toHaveBeenCalledTimes(2)
  })

  it('keeps historical artifact versions read-only because regeneration requires the latest base', () => {
    latestBriefVersion = 2
    renderView('/tasks/task-1/artifacts?artifact=research_brief&version=1')

    expect(screen.getByRole('button', { name: '定向再生成' })).toBeDisabled()
    expect(screen.getByText(/历史版本仅供阅读/)).toBeInTheDocument()
  })

  it('keeps the basis tab and report context when selecting an artifact type and version', async () => {
    latestBriefVersion = 2
    renderView('/tasks/task-1/basis?tab=artifacts&reportVersion=7&section=conclusion')
    await userEvent.click(screen.getByRole('button', { name: /证据图谱/ }))
    expect(screen.getByTestId('location')).toHaveTextContent('tab=artifacts')
    expect(screen.getByTestId('location')).toHaveTextContent('reportVersion=7')
    await userEvent.click(screen.getByRole('button', { name: /研究简报/ }))
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /版本/ }), '1')
    expect(screen.getByTestId('location')).toHaveTextContent('tab=artifacts')
    expect(screen.getByTestId('location')).toHaveTextContent('version=1')
  })

  it('retains unknown execution and its original request through dialog close and version updates', async () => {
    regenerate.mockRejectedValueOnce(new MOError(0, 'transport_timeout', 'private failure'))
    renderView()
    await userEvent.click(screen.getByRole('button', { name: '定向再生成' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Preserve this exact request')
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '执行再生成' }))
    expect(await screen.findByText('结果待核对')).toBeInTheDocument()
    expect(screen.queryByText('private failure')).not.toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toBeDisabled()
    const original = structuredClone(regenerate.mock.calls[0][0])
    latestBriefVersion = 2
    await userEvent.click(screen.getByRole('button', { name: '关闭并保留反馈' }))
    await userEvent.click(screen.getByRole('button', { name: '继续本次再生成' }))
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toHaveValue('Preserve this exact request')
    expect(regenerate).toHaveBeenCalledTimes(1)
    regenerate.mockRejectedValueOnce(new MOError(409, 'VERSION_CONFLICT', 'private conflict'))
    await userEvent.click(screen.getByRole('button', { name: '核对本次执行结果' }))
    await waitFor(() => expect(regenerate).toHaveBeenCalledTimes(2))
    expect(regenerate.mock.calls[1][0]).toEqual(original)
    expect(await screen.findByText('结果待核对')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '放弃本次反馈' })).toBeDisabled()
    expect(screen.getByRole('textbox', { name: '再生成反馈' })).toHaveValue('Preserve this exact request')
  })

  it.each(['preview', 'approve'] as const)('reconciles an unknown %s with the same identity and never executes', async (stage) => {
    if (stage === 'preview') vi.mocked(createRegenerationPlan).mockRejectedValueOnce(new MOError(0, 'transport_timeout', 'private'))
    else vi.mocked(approveRegenerationPlan).mockRejectedValueOnce(new MOError(0, 'transport_timeout', 'private'))
    renderView()
    await userEvent.click(screen.getByRole('button', { name: '定向再生成' }))
    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), 'Only approved changes')
    await userEvent.click(screen.getByRole('button', { name: '预览再生成计划' }))
    if (stage === 'approve') await userEvent.click(await screen.findByRole('button', { name: '批准再生成计划' }))
    await userEvent.click(await screen.findByRole('button', { name: '核对本次计划状态' }))
    const calls = stage === 'preview' ? vi.mocked(createRegenerationPlan).mock.calls : vi.mocked(approveRegenerationPlan).mock.calls
    expect(calls).toHaveLength(2)
    expect(calls[0]).toEqual(calls[1])
    expect(regenerate).not.toHaveBeenCalled()
  })
})
