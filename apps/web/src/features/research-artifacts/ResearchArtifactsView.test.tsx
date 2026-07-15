import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  useArtifact,
  useArtifactIndex,
  useArtifactVersions,
  useRegenerateArtifact,
} from '@/api/artifacts'
import { createIdempotencyKey } from '@/lib/idempotencyKey'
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
    useArtifact: vi.fn(),
    useArtifactIndex: vi.fn(),
    useArtifactVersions: vi.fn(),
    useRegenerateArtifact: vi.fn(),
  }
})

vi.mock('@/lib/idempotencyKey', () => ({
  createIdempotencyKey: vi.fn(() => 'artifact-regenerate:uuid-1'),
}))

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
  beforeEach(() => {
    regenerate.mockReset()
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
    const submit = within(dialog).getByRole('button', { name: '创建新版本' })
    expect(submit).toBeDisabled()

    await userEvent.type(screen.getByRole('textbox', { name: '再生成反馈' }), '补充缺失的基准数据。')
    await userEvent.click(submit)

    await waitFor(() => expect(regenerate).toHaveBeenCalledTimes(1))
    expect(regenerate).toHaveBeenCalledWith({
      taskId: 'task-1',
      artifactType: 'research_brief',
      payload: {
        base_version: 1,
        feedback: '补充缺失的基准数据。',
        idempotency_key: 'artifact-regenerate:uuid-1',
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
    await userEvent.click(within(nextDialog).getByRole('button', { name: '创建新版本' }))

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
})
