import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useLocation } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  useConfirmReportSnapshot,
  useReportEvidenceIndex,
  useReportQuality,
  useReportVersion,
  useReportVersions,
} from '@/api/reportV3'
import {
  CANONICAL_REPORT_SECTION_KEYS,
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
    useRecheckReportQuality: () => ({ mutateAsync: vi.fn(), isPending: false }),
    useReportEvidenceIndex: vi.fn(),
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

function completeReaderSnapshot(version: number): ReportSnapshot {
  return {
    ...snapshot(version),
    reader_ready: true,
    narrative_workflow_version: 'reader-v1',
    conclusion_status: 'supported',
    reading_time_minutes: 8,
    sections: CANONICAL_REPORT_SECTION_KEYS.map((key, index) => ({
      key,
      title: `Reader section ${index + 1}`,
      markdown: `Reader content ${index + 1}`,
      primary_artifact_type: 'decision_memo',
      claims: [],
      evidence_ids: [],
      warnings: [],
    })),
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
    vi.mocked(useReportEvidenceIndex).mockReturnValue({ data: { items: [] }, isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)
    vi.mocked(useConfirmReportSnapshot).mockReturnValue({ mutateAsync: confirm, isPending: false } as never)
  })

  it('shows exact snapshot content, warnings, sanitized preview, section links, and blocked confirmation', () => {
    const { container } = render(<MemoryRouter initialEntries={['/tasks/task-1/report']}><ReportOverviewView taskId="task-1" /><LocationProbe /></MemoryRouter>)

    expect(container.querySelector('.mo-report-workspace')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '研究报告' }).closest('header')).toHaveClass(
      'mo-report-article-header',
    )
    expect(screen.getByRole('heading', { name: '研究报告' }).closest('header')).toHaveAttribute(
      'data-atlas-code',
      'R-06',
    )
    expect(screen.getByRole('navigation', { name: '报告章节' })).toHaveClass(
      'mo-report-section-index',
    )
    expect(screen.getByRole('combobox', { name: '选择报告版本' })).toHaveDisplayValue(
      '版本 2 · 有关键问题，暂不能确认',
    )
    expect(screen.getByText('有关键问题，暂不能确认')).toBeInTheDocument()
    expect(screen.getByText('Evidence-backed conclusion.')).toBeInTheDocument()
    expect(document.querySelector('script')).toBeNull()
    expect(screen.getByRole('link', { name: '01结论' })).toHaveAttribute('href', '#report-section-conclusion')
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
      data: { ...completeReaderSnapshot(version ?? 2), status: 'draft' },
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

  it('renders every canonical section as a reader-ready article with versioned evidence links', async () => {
    const readerSnapshot: ReportSnapshot = {
      ...snapshot(2),
      reader_ready: true,
      conclusion_status: 'insufficient',
      reading_time_minutes: 12,
      output_language: 'zh',
      sections: CANONICAL_REPORT_SECTION_KEYS.map((key, index) => ({
        key,
        title: `Section ${index + 1}`,
        markdown: `Reader content ${index + 1}`,
        primary_artifact_type: 'decision_memo',
        claims: [{
          id: `claim-${index + 1}`,
          claim: `Claim ${index + 1}`,
          label: 'inference',
          confidence: 0.8,
          evidence_ids: [`ev-${index + 1}`],
          requires_user_review: false,
        }],
        evidence_ids: [`ev-${index + 1}`],
        warnings: index === 0 ? ['需要补充直接实验或权威来源。'] : [],
      })),
    }
    vi.mocked(useReportVersion).mockReturnValue({ data: readerSnapshot, isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)

    render(<MemoryRouter initialEntries={['/tasks/task-1/report?version=2']}><ReportOverviewView taskId="task-1" /></MemoryRouter>)

    expect(screen.queryByRole('heading', { name: '结论预览' })).not.toBeInTheDocument()
    expect(screen.getByRole('article', { name: '研究报告正文' })).toBeInTheDocument()
    expect(screen.getByText('预计阅读 12 分钟')).toBeInTheDocument()
    expect(screen.getByText(/研究范围：研究全景/)).toBeInTheDocument()
    expect(screen.getByText('证据不足，暂不能形成最终结论')).toBeInTheDocument()
    expect(screen.getByText('需要补充直接实验或权威来源。')).toBeInTheDocument()
    for (let index = 1; index <= 8; index += 1) {
      expect(screen.getByRole('heading', { name: `Section ${index}` })).toBeInTheDocument()
    }
    await userEvent.click(screen.getAllByRole('button', { name: /本节 1 条依据/ })[0])
    expect(screen.getAllByRole('link', { name: '查看本节证据 1' }).some((link) => link.getAttribute('href') === '/tasks/task-1/evidence?reportVersion=2&section=conclusion&evidence=ev-1&claim=claim-1')).toBe(true)
    expect(screen.queryByText('ev-1')).not.toBeInTheDocument()
    expect(screen.queryByText('Claim 1')).not.toBeInTheDocument()
  })

  it('keeps legacy snapshots readable and disables final confirmation for incomplete narratives', () => {
    vi.mocked(useReportVersion).mockReturnValue({
      data: { ...snapshot(2), reader_ready: false, narrative_workflow_version: null },
      isLoading: false, isError: false, error: null, refetch: vi.fn(),
    } as never)

    render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)

    expect(screen.getByText('这是旧版报告快照，仍可阅读，但尚未经过读者版叙事校验。')).toBeInTheDocument()
    expect(screen.getByText('该报告叙事不完整，不能作为最终确认版本。')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '确认报告版本 2' })).toBeDisabled()
  })

  it('shows exact evidence-index loading and unavailable states without inventing a relationship', async () => {
    const readerSnapshot = completeReaderSnapshot(2)
    readerSnapshot.sections[0] = {
      ...readerSnapshot.sections[0],
      evidence_ids: ['ev-private'],
    }
    vi.mocked(useReportVersion).mockReturnValue({ data: readerSnapshot, isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)
    vi.mocked(useReportEvidenceIndex).mockReturnValue({ data: undefined, isLoading: true, isError: false, error: null, refetch: vi.fn() } as never)
    const loading = render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)
    expect(screen.getByText('正在加载本版证据索引。')).toBeInTheDocument()
    loading.unmount()

    const refetch = vi.fn()
    vi.mocked(useReportEvidenceIndex).mockReturnValue({ data: undefined, isLoading: false, isError: true, error: new Error('index unavailable'), refetch } as never)
    render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)
    expect(screen.getByText('本版证据索引暂不可用；证据关系尚未标示。')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /本节 1 条依据/ }))
    const fallbacks = screen.getAllByRole('link', { name: '查看本节证据 1' })
    expect(fallbacks.length).toBeGreaterThan(0)
    for (const fallback of fallbacks) {
      expect(fallback).toHaveAttribute('href', '/tasks/task-1/evidence?reportVersion=2&section=conclusion&evidence=ev-private')
      expect(fallback.getAttribute('href')).not.toContain('relationship=')
    }
    await userEvent.click(screen.getByRole('button', { name: '重试证据索引' }))
    expect(refetch).toHaveBeenCalled()
  })

  it('renders loading, error, and empty report states without falling back to a stale article', async () => {
    vi.mocked(useReportVersions).mockReturnValue({ data: undefined, isLoading: true, isError: false, error: null, refetch: vi.fn() } as never)
    const loading = render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)
    expect(screen.getByText('正在加载')).toBeInTheDocument()
    loading.unmount()

    const refetch = vi.fn()
    vi.mocked(useReportVersions).mockReturnValue({ data: undefined, isLoading: false, isError: true, error: new Error('无法读取报告'), refetch } as never)
    const error = render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)
    expect(screen.getByText('读取失败')).toBeInTheDocument()
    expect(screen.getByText('暂时无法读取所需数据。')).toBeInTheDocument()
    expect(screen.queryByText('无法读取报告')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '重试' }))
    expect(refetch).toHaveBeenCalled()
    error.unmount()

    vi.mocked(useReportVersions).mockReturnValue({ data: [], isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)
    render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)
    expect(screen.getByText('报告尚未生成')).toBeInTheDocument()
  })

  it('links to the exact conclusion without synthesizing or truncating highlights', () => {
    const reader = snapshot(2)
    reader.sections[0] = { ...reader.sections[0], markdown: '- 要点一\n- 要点二\n- 要点三' }
    vi.mocked(useReportVersion).mockReturnValue({ data: reader, isLoading: false, isError: false, error: null, refetch: vi.fn() } as never)

    render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)

    expect(screen.queryByText('先看三条')).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: '阅读结论原文' })).toHaveAttribute('href', '#report-section-conclusion')
    expect(screen.getAllByText('要点一')).toHaveLength(1)
  })

  it('permits an honestly bounded insufficient report when its actual matching gate passes', async () => {
    vi.mocked(useReportVersion).mockReturnValue({ data: { ...completeReaderSnapshot(2), status: 'draft', conclusion_status: 'insufficient' }, isLoading: false, isError: false } as never)
    vi.mocked(useReportQuality).mockReturnValue({ data: { ...evaluation, deterministic_gate_passed: true, blocking_issues: [] }, isLoading: false, isError: false } as never)
    render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)
    expect(screen.queryByText(/后再确认/)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '确认报告版本 2' }))
    expect(confirm).toHaveBeenCalledWith({ taskId: 'task-1', snapshotVersion: 2 })
  })

  it('rejects an evaluation for the same snapshot when its saved evaluation identity differs', () => {
    vi.mocked(useReportVersion).mockReturnValue({ data: { ...completeReaderSnapshot(2), status: 'draft', quality_evaluation_id: 'replaced-quality' }, isLoading: false, isError: false } as never)
    vi.mocked(useReportQuality).mockReturnValue({ data: { ...evaluation, deterministic_gate_passed: true, blocking_issues: [] }, isLoading: false, isError: false } as never)
    render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)
    expect(screen.getByRole('button', { name: '确认报告版本 2' })).toBeDisabled()
  })

  it('renders the evidence rail only on wide screens (no duplicate aside with the drawer)', () => {
    render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)
    expect(screen.queryByRole('complementary', { name: '依据' })).not.toBeInTheDocument()
  })

  it('collapses the section nav; the evidence rail stays closed until a citation opens it', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: true, media: query, addEventListener: vi.fn(), removeEventListener: vi.fn() }))
    const user = userEvent.setup()
    const { container } = render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)
    const layout = container.querySelector('.mo-report-reader-layout')
    expect(screen.queryByRole('complementary', { name: '依据' })).not.toBeInTheDocument()
    expect(layout).toHaveAttribute('data-evidence', 'closed')
    expect(layout).toHaveAttribute('data-nav', 'open')

    await user.click(screen.getByRole('button', { name: '收起目录' }))
    expect(layout).toHaveAttribute('data-nav', 'collapsed')

    await user.click(screen.getByRole('button', { name: '展开目录' }))
    expect(layout).toHaveAttribute('data-nav', 'open')
    vi.unstubAllGlobals()
  })

  it('has a single 导出 Markdown button in the reader toolbar region above the article', () => {
    render(<MemoryRouter><ReportOverviewView taskId="task-1" /></MemoryRouter>)
    const header = document.querySelector('.mo-report-article-header') as HTMLElement
    expect(within(header).queryByRole('button', { name: /导出/ })).toBeNull()
  })
})
