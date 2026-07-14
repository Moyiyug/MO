import { render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import {
  QUALITY_DIMENSIONS,
  type ReportQualityEvaluation,
} from '@/types'

import { QualityGatePanel } from './components/QualityGatePanel'
import { ReportConfirmBar } from './components/ReportConfirmBar'

const evaluation: ReportQualityEvaluation = {
  id: 'quality-2', snapshot_id: 'snapshot-2', task_id: 'task-1', evaluator_version: 'deterministic-v1', deterministic_gate_passed: false,
  dimensions: QUALITY_DIMENSIONS.map((dimension, index) => ({ dimension, score: 90 - index, reasons: [`Reason ${index + 1}`], issue_codes: [] })),
  aggregate_score: 98,
  blocking_issues: [{ code: 'EVIDENCE_REFERENCE_MISSING', message: 'A critical evidence reference is missing.', blocking: true, artifact_type: 'evidence_map', claim_id: 'claim-1', evidence_id: 'ev-missing' }],
  non_blocking_issues: [{ code: 'PENDING_REVIEW', message: 'One recommendation remains pending.', blocking: false, artifact_type: 'decision_memo', claim_id: null, evidence_id: null }],
  evaluator_warnings: ['Pending manual review remains visible.'],
  created_at: '2026-07-14T01:00:00Z',
}

describe('QualityGatePanel', () => {
  it('renders all six dimensions but places blockers before aggregate score', () => {
    render(<MemoryRouter><QualityGatePanel taskId="task-1" evaluation={evaluation} /></MemoryRouter>)

    for (const dimension of QUALITY_DIMENSIONS) {
      expect(screen.getByTestId(`quality-dimension-${dimension}`)).toBeInTheDocument()
    }
    const blocker = screen.getByText('A critical evidence reference is missing.')
    const aggregate = screen.getByText('综合分 98')
    expect(blocker.compareDocumentPosition(aggregate) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(screen.getByText('Pending manual review remains visible.')).toBeInTheDocument()
  })

  it('links affected artifacts, claims, and evidence and disables blocked confirmation', () => {
    render(
      <MemoryRouter>
        <QualityGatePanel taskId="task-1" evaluation={evaluation} />
        <ReportConfirmBar snapshotVersion={2} blocked qualityMatches status="blocked" pending={false} onConfirm={vi.fn()} />
      </MemoryRouter>,
    )

    const issue = screen.getByRole('listitem', { name: 'EVIDENCE_REFERENCE_MISSING' })
    expect(within(issue).getByRole('link', { name: '证据图谱' })).toHaveAttribute('href', '/tasks/task-1/artifacts?artifact=evidence_map')
    expect(within(issue).getByRole('link', { name: 'claim-1' })).toHaveAttribute('href', '/tasks/task-1/evidence?claim=claim-1')
    expect(within(issue).getByRole('link', { name: 'ev-missing' })).toHaveAttribute('href', '/tasks/task-1/evidence?evidence=ev-missing')
    expect(screen.getByRole('button', { name: '确认报告版本 2' })).toBeDisabled()
    expect(screen.getByText('存在关键质量问题，不能确认。')).toBeInTheDocument()
  })

  it('treats a blocked snapshot status as authoritative even if issue data is inconsistent', () => {
    render(
      <ReportConfirmBar
        snapshotVersion={3}
        blocked={false}
        qualityMatches
        status="blocked"
        pending={false}
        onConfirm={vi.fn()}
      />,
    )

    expect(screen.getByRole('button', { name: '确认报告版本 3' })).toBeDisabled()
  })
})
