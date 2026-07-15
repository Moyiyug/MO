import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useEvidence } from '@/api/evidence'
import { useEvidenceRelationships } from '@/features/evidence/useEvidenceRelationships'
import type { EvidenceItem } from '@/types'

import { EvidenceView } from './EvidenceView'

vi.mock('@/api/evidence', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/evidence')>()
  return { ...actual, useEvidence: vi.fn() }
})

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

describe('EvidenceView', () => {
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
    await waitFor(() => expect(screen.getByRole('button', { name: '查看证据 ev-missing' })).toHaveFocus())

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
})
