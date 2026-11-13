import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { GlobalShell } from '@/app/layouts/GlobalShell'

import { useEvidence } from '@/api/evidence'
import { useReportEvidenceIndex } from '@/api/reportV3'
import { useEvidenceRelationships } from '@/features/evidence/useEvidenceRelationships'
import type { EvidenceItem } from '@/types'

import { EvidenceView } from './EvidenceView'
import { EvidenceRelationshipPanel } from './components/EvidenceRelationshipPanel'

vi.mock('@/api/evidence', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/evidence')>()
  return { ...actual, useEvidence: vi.fn() }
})

vi.mock('@/api/reportV3', () => ({
  useReportEvidenceIndex: vi.fn(),
}))

vi.mock('@/features/evidence/useEvidenceRelationships', () => ({
  useEvidenceRelationships: vi.fn(),
}))

const items: EvidenceItem[] = [
  {
    id: 'ev-strong', task_id: 'task-1', source_type: 'repo_file', source_uri: 'repo://alpha/readme', locator: 'README.md:10',
    quote_or_summary: 'Alpha implementation details', strength: 'strong', material_type: null, used_by: ['repo_ingest'], created_at: '2026-07-14T00:00:00Z',
  },
  {
    id: 'ev-weak', task_id: 'task-1', source_type: 'paper', source_uri: 'paper://beta', locator: null,
    quote_or_summary: 'Beta benchmark is small', strength: 'weak', material_type: null, used_by: [], created_at: '2026-07-14T00:01:00Z',
  },
  {
    id: 'ev-missing', task_id: 'task-1', source_type: 'web', source_uri: 'https://example.test/gamma', locator: null,
    quote_or_summary: 'Gamma claim has no primary source', strength: 'missing', material_type: null, used_by: [], created_at: '2026-07-14T00:02:00Z',
  },
]

function LocationProbe() {
  return <output data-testid="location-search">{useLocation().search}</output>
}

function MissingTargetHarness() {
  const navigate = useNavigate()
  return <>
    <button type="button" onClick={() => navigate('/tasks/task-1/evidence?evidence=ev-missing-b')}>switch missing target</button>
    <EvidenceView taskId="task-1" />
  </>
}

describe('EvidenceView', () => {
  it('retains a live search and source filter through evidence query navigation in the real shell', async () => {
    render(<MemoryRouter initialEntries={['/tasks/task-1/evidence']}><Routes><Route element={<GlobalShell />}><Route path="/tasks/:taskId/evidence" element={<EvidenceView taskId="task-1" />} /></Route></Routes><LocationProbe /></MemoryRouter>)
    const input = screen.getByRole('searchbox', { name: '搜索证据' })
    await userEvent.type(input, 'Gamma')
    expect(screen.getByRole('searchbox', { name: '搜索证据' })).toBe(input)
    expect(input).toHaveValue('Gamma')
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '来源类型' }), 'web')
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '关联论断' }), 'claim-gamma')
    expect(screen.getByTestId('location-search')).toHaveTextContent('claim=claim-gamma')
    expect(input).toHaveValue('Gamma')
    expect(screen.getByRole('combobox', { name: '来源类型' })).toHaveValue('web')
    expect(within(screen.getByRole('list', { name: '证据列表' })).getByText('E-03')).toBeInTheDocument()
  })

  it('keeps current evidence numbering stable after filtering', async () => {
    render(<MemoryRouter initialEntries={['/tasks/task-1/evidence']}><EvidenceView taskId="task-1" /></MemoryRouter>)
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '来源类型' }), 'web')
    const list = screen.getByRole('list', { name: '证据列表' })
    expect(within(list).getByText('E-03')).toBeInTheDocument()
    expect(within(list).queryByText('E-01')).not.toBeInTheDocument()
  })

  it('does not fall back to current evidence for a malformed historical version', () => {
    render(<MemoryRouter initialEntries={['/tasks/task-1/evidence?reportVersion=bad']}><EvidenceView taskId="task-1" /></MemoryRouter>)
    expect(useEvidence).toHaveBeenLastCalledWith('task-1', false)
    expect(screen.getByText(/链接中的报告版本无效/)).toBeInTheDocument()
    expect(screen.queryByText('Alpha implementation details')).not.toBeInTheDocument()
  })

  it('keeps the exact report return available even when all historical evidence is missing', () => {
    vi.mocked(useReportEvidenceIndex).mockReturnValue({ data: { items: [], unresolved_references: [], later_versions: [] }, isLoading: false, isError: false } as never)
    render(<MemoryRouter initialEntries={['/tasks/task-1/evidence?reportVersion=1&section=conclusion&evidence=deleted']}><EvidenceView taskId="task-1" /></MemoryRouter>)
    expect(screen.getByRole('link', { name: '在报告中查看' })).toHaveAttribute('href', '/tasks/task-1/report/conclusion?version=1&evidence=deleted')
    expect(screen.getByText('链接的证据不存在')).toBeInTheDocument()
  })
  it('does not request latest evidence or latest artifact relationships in a historical report', () => {
    render(<MemoryRouter initialEntries={['/tasks/task-1/evidence?reportVersion=1&section=conclusion']}><EvidenceView taskId="task-1" /></MemoryRouter>)
    expect(useEvidence).toHaveBeenLastCalledWith('task-1', false)
    expect(useEvidenceRelationships).toHaveBeenLastCalledWith('task-1', false)
  })
  beforeEach(() => {
    vi.mocked(useEvidence).mockReturnValue({
      data: items,
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never)
    vi.mocked(useEvidenceRelationships).mockReturnValue({
      relationships: {
        'ev-weak': {
          evidenceId: 'ev-weak',
          artifacts: [],
          claims: [{
            claimId: 'claim-gamma',
            claim: 'Gamma is production ready',
            label: 'pending',
            artifactType: 'evidence_map',
            artifactId: 'map-1',
            artifactVersion: 2,
          }],
          missingClaimIds: [],
        },
        'ev-missing': {
          evidenceId: 'ev-missing',
          artifacts: [{ artifactType: 'evidence_map', artifactId: 'map-1', version: 2 }],
          claims: [{
            claimId: 'claim-gamma',
            claim: 'Gamma is production ready',
            label: 'pending',
            artifactType: 'evidence_map',
            artifactId: 'map-1',
            artifactVersion: 2,
          }],
          missingClaimIds: ['claim-deleted'],
        },
      },
      isLoading: false,
      hasError: false,
    })
    vi.mocked(useReportEvidenceIndex).mockReturnValue({
      data: {
        task_id: 'task-1',
        report_version: 1,
        snapshot_id: 'snapshot-1',
        items: [{
          reader_ref: 'E01', evidence_id: 'ev-strong', source_title: 'alpha/readme',
          source_type: 'repo_file', source_uri: 'repo://alpha/readme', locator: 'README.md:10',
          strength: 'strong', relationship: 'support', excerpt: 'Alpha implementation details',
          captured_at: '2026-07-14T00:00:00Z', affected_section_keys: ['method_comparison'],
          affected_claim_ids: ['claim-alpha'], artifact_references: [], artifact_provenance: [],
          also_used_in_report_versions: [],
        }, {
          reader_ref: 'E02', evidence_id: 'ev-weak', source_title: 'beta paper',
          source_type: 'paper', source_uri: 'paper://beta', locator: null,
          strength: 'weak', relationship: 'support', excerpt: 'Beta benchmark is small',
          captured_at: '2026-07-14T00:01:00Z', affected_section_keys: ['method_comparison'],
          affected_claim_ids: ['claim-alpha'], artifact_references: [], artifact_provenance: [],
          also_used_in_report_versions: [],
        }],
        prior_versions: [], later_versions: [2],
      },
      isLoading: false,
      isError: false,
    } as never)
  })

  it('keeps weak and missing evidence visible and focuses the query-string target', async () => {
    render(
      <MemoryRouter initialEntries={['/tasks/task-1/evidence?evidence=ev-missing']}>
        <EvidenceView taskId="task-1" />
      </MemoryRouter>,
    )

    const evidenceList = screen.getByRole('list', { name: '证据列表' })
    expect(screen.getByText('Beta benchmark is small')).toBeInTheDocument()
    expect(within(evidenceList).getByText('弱证据')).toBeInTheDocument()
    expect(within(evidenceList).getByText('Gamma claim has no primary source')).toBeInTheDocument()
    expect(within(evidenceList).getByText('缺失证据')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByRole('button', { name: /Gamma claim has no primary source/ })).toHaveFocus())
    expect(screen.queryByRole('button', { name: /ev-missing/ })).not.toBeInTheDocument()

    await userEvent.selectOptions(screen.getByRole('combobox', { name: '来源类型' }), 'repo_file')
    expect(within(screen.getByRole('list', { name: '证据列表' })).getByText('Gamma claim has no primary source')).toBeInTheDocument()
  })

  it('shows bidirectional claim/artifact context and preserves missing links as warnings', () => {
    render(
      <MemoryRouter initialEntries={['/tasks/task-1/evidence?evidence=ev-missing']}>
        <EvidenceView taskId="task-1" />
      </MemoryRouter>,
    )

    const panel = screen.getByRole('region', { name: '证据关系' })
    const results = screen.getByRole('heading', { name: '证据索引' }).closest('section')
    expect(results).toHaveClass('min-w-0')
    expect(results?.parentElement).toHaveClass('min-w-0')
    expect(panel).toHaveClass('min-w-0')
    expect(within(panel).getByText('Gamma is production ready')).toBeInTheDocument()
    expect(within(panel).getByLabelText('论断标签：待确认')).toBeInTheDocument()
    const artifactLinks = within(panel).getAllByRole('link', { name: /证据图谱/ })
    expect(artifactLinks).not.toHaveLength(0)
    for (const link of artifactLinks) {
      expect(link).toHaveAttribute(
        'href',
        '/tasks/task-1/artifacts?artifact=evidence_map&version=2',
      )
    }
    expect(within(panel).getByText(/claim-deleted/)).toBeInTheDocument()
    expect(within(panel).getByText(/关联对象缺失/)).toBeInTheDocument()
  })

  it('applies a claim deep link as an actionable relationship filter', () => {
    render(
      <MemoryRouter initialEntries={['/tasks/task-1/evidence?claim=claim-gamma']}>
        <EvidenceView taskId="task-1" />
      </MemoryRouter>,
    )

    const list = screen.getByRole('list', { name: '证据列表' })
    expect(within(list).getByText('Gamma claim has no primary source')).toBeInTheDocument()
    expect(within(list).queryByText('Alpha implementation details')).not.toBeInTheDocument()
    expect(screen.getByRole('combobox', { name: '关联论断' })).toHaveValue('claim-gamma')
  })

  it('renders reader references for an exact report version and keeps UUIDs in technical details', async () => {
    render(
      <MemoryRouter initialEntries={['/tasks/task-1/evidence?reportVersion=1&section=method_comparison&evidence=ev-strong']}>
        <EvidenceView taskId="task-1" />
      </MemoryRouter>,
    )

    expect(useReportEvidenceIndex).toHaveBeenCalledWith('task-1', 1)
    expect(screen.getByText('正在查看报告 v1 的历史证据')).toBeInTheDocument()
    expect(screen.getByText('E01')).toBeInTheDocument()
    expect(screen.getByText('alpha/readme')).toBeInTheDocument()
    expect(screen.queryByText('Gamma claim has no primary source')).not.toBeInTheDocument()
    expect(screen.queryByText('ev-strong')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /ev-strong/ })).not.toBeInTheDocument()

    await userEvent.click(screen.getByText('技术详情'))
    expect(screen.getByText('ev-strong')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '在报告中查看' })).toHaveAttribute(
      'href',
      '/tasks/task-1/report/method_comparison?version=1&evidence=ev-strong',
    )
  })

  it('preserves reader report query state when selecting another evidence item', async () => {
    render(
      <MemoryRouter initialEntries={['/tasks/task-1/evidence?reportVersion=1&section=method_comparison&evidence=ev-strong&claim=claim-alpha&relationship=support']}>
        <EvidenceView taskId="task-1" />
        <LocationProbe />
      </MemoryRouter>,
    )

    await userEvent.click(screen.getByRole('button', { name: /E02/ }))
    expect(screen.getByTestId('location-search')).toHaveTextContent(
      '?reportVersion=1&section=method_comparison&evidence=ev-weak&claim=claim-alpha&relationship=support',
    )
  })

  it('writes claim filter changes back to the URL without dropping reader state', async () => {
    render(
      <MemoryRouter initialEntries={['/tasks/task-1/evidence?reportVersion=1&section=method_comparison&evidence=ev-strong&claim=claim-alpha&relationship=support']}>
        <EvidenceView taskId="task-1" />
        <LocationProbe />
      </MemoryRouter>,
    )

    await userEvent.selectOptions(screen.getAllByRole('combobox')[2], 'all')
    expect(screen.getByTestId('location-search')).toHaveTextContent(
      '?reportVersion=1&section=method_comparison&evidence=ev-strong&relationship=support',
    )
  })

  it('does not let latest artifact claims filter an exact historical evidence index', () => {
    render(
      <MemoryRouter initialEntries={['/tasks/task-1/evidence?reportVersion=1&claim=claim-gamma']}>
        <EvidenceView taskId="task-1" />
      </MemoryRouter>,
    )

    expect(screen.queryByText('Beta benchmark is small')).not.toBeInTheDocument()
    expect(screen.queryByText('Gamma claim has no primary source')).not.toBeInTheDocument()
  })

  it('hides a missing evidence deep-link UUID until technical details are expanded', async () => {
    render(
      <MemoryRouter initialEntries={['/tasks/task-1/evidence?evidence=ev-not-found-uuid']}>
        <EvidenceView taskId="task-1" />
      </MemoryRouter>,
    )

    expect(screen.queryByText('ev-not-found-uuid')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /ev-not-found-uuid/ })).not.toBeInTheDocument()
    await userEvent.click(screen.getAllByText(/技术详情/)[0])
    expect(screen.getByText('ev-not-found-uuid')).toBeInTheDocument()
  })

  it('hides a missing relationship target UUID until technical details are expanded', async () => {
    render(
      <MemoryRouter>
        <EvidenceRelationshipPanel
          taskId="task-1"
          missingTargetId="ev-panel-missing-uuid"
          relationshipLoadFailed={false}
        />
      </MemoryRouter>,
    )

    expect(screen.queryByText('ev-panel-missing-uuid')).not.toBeInTheDocument()
    await userEvent.click(screen.getByText(/技术详情/))
    expect(screen.getByText('ev-panel-missing-uuid')).toBeInTheDocument()
  })

  it('resets valid evidence technical details when the selected evidence changes', async () => {
    render(
      <MemoryRouter initialEntries={['/tasks/task-1/evidence']}>
        <EvidenceView taskId="task-1" />
      </MemoryRouter>,
    )

    await userEvent.click(screen.getByText(/技术详情/))
    expect(screen.getByText('ev-strong')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /Beta benchmark/ }))

    expect(screen.queryByText('ev-strong')).not.toBeInTheDocument()
    expect(screen.queryByText('ev-weak')).not.toBeInTheDocument()
  })

  it('resets both missing-target technical detail disclosures when the target changes', async () => {
    render(
      <MemoryRouter initialEntries={['/tasks/task-1/evidence?evidence=ev-missing-a']}>
        <MissingTargetHarness />
      </MemoryRouter>,
    )

    for (const details of screen.getAllByText(/技术详情/)) await userEvent.click(details)
    expect(screen.getAllByText('ev-missing-a')).toHaveLength(2)
    await userEvent.click(screen.getByRole('button', { name: 'switch missing target' }))

    expect(screen.queryAllByText('ev-missing-a')).toHaveLength(0)
    expect(screen.queryAllByText('ev-missing-b')).toHaveLength(0)
  })
})
