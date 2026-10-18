import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { ReportEvidenceIndexItem } from '@/types'

import { ReportEvidencePanel, type PanelSelection } from './ReportEvidencePanel'

function evidence(id: string, readerRef: string): ReportEvidenceIndexItem {
  return {
    reader_ref: readerRef,
    evidence_id: id,
    source_title: `来源 ${readerRef}`,
    source_type: 'paper',
    source_uri: 'https://example.com/paper',
    locator: null,
    strength: 'strong',
    relationship: 'support',
    excerpt: '摘录',
    captured_at: '2026-10-17T00:00:00Z',
    affected_section_keys: ['conclusion'],
    affected_claim_ids: [],
    artifact_references: [],
    artifact_provenance: [],
    also_used_in_report_versions: [],
  }
}

function selection(extra: Partial<PanelSelection> = {}): PanelSelection {
  return {
    sectionKey: 'conclusion',
    sectionTitle: '结论',
    rows: [
      { evidenceId: 'ev-1', number: 1, anchor: 'cite-conclusion-E01', evidence: evidence('ev-1', 'E01') },
      { evidenceId: 'ev-2', number: 2, anchor: 'cite-conclusion-E02', evidence: evidence('ev-2', 'E02') },
    ],
    ...extra,
  }
}

function renderPanel(value: PanelSelection | null, onClose = vi.fn()) {
  return render(<MemoryRouter>
    <ReportEvidencePanel taskId="task-1" reportVersion={2} selection={value} onClose={onClose} />
  </MemoryRouter>)
}

describe('ReportEvidencePanel', () => {
  it('shows the empty hint when nothing is selected', () => {
    renderPanel(null)
    expect(screen.getByText('点击正文里的 [n]，在这里查看依据。')).toBeInTheDocument()
  })

  it('shows one number per card that matches the superscript, not the global reader ref', () => {
    renderPanel(selection({ rows: [{ evidenceId: 'ev-9', number: 1, anchor: 'cite-conclusion-E01', evidence: evidence('ev-9', 'E09') }] }))
    expect(screen.getAllByText('[1]')).toHaveLength(1)
    expect(screen.queryByText('[E09]')).not.toBeInTheDocument()
  })

  it('renders one card per row and marks the active anchor', () => {
    renderPanel(selection({ activeAnchor: 'cite-conclusion-E02' }))
    const cards = document.querySelectorAll('.mo-evidence-card')
    expect(cards).toHaveLength(2)
    expect(cards[0]).not.toHaveAttribute('data-active')
    expect(cards[1]).toHaveAttribute('data-active')
    expect(screen.getByText('[2]')).toBeInTheDocument()
  })

  it('falls back to the evidence link when the row has no details', () => {
    renderPanel(selection({
      rows: [{ evidenceId: 'ev-missing' }],
      activeAnchor: undefined,
    }))
    expect(screen.getByRole('link', { name: '查看本节证据 1' })).toHaveAttribute(
      'href',
      '/tasks/task-1/evidence?reportVersion=2&section=conclusion&evidence=ev-missing',
    )
  })

  it('calls onClose from the close button', async () => {
    const onClose = vi.fn()
    renderPanel(selection(), onClose)
    await userEvent.click(screen.getByRole('button', { name: '关闭依据面板' }))
    expect(onClose).toHaveBeenCalled()
  })
})
