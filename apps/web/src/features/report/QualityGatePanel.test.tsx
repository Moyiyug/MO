import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import {
  QUALITY_DIMENSIONS,
  type ReportQualityEvaluation,
} from '@/types'

import { gateVerdict } from '@/lib/uiCopy'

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

  it('uses reader-friendly evidence context and hides raw claim/evidence ids', () => {
    render(
      <MemoryRouter>
        <QualityGatePanel taskId="task-1" reportVersion={2} evaluation={evaluation} evidenceIndex={[{
          reader_ref: 'E01', evidence_id: 'ev-missing', source_title: '原始实验论文', source_type: 'paper', source_uri: 'https://example.com', locator: '表 2', strength: 'strong', relationship: 'gap', excerpt: '', captured_at: '', affected_section_keys: ['conclusion'], affected_claim_ids: ['claim-1'], artifact_references: [], artifact_provenance: [], also_used_in_report_versions: [],
        }]} />
        <ReportConfirmBar snapshotVersion={2} blocked qualityMatches status="blocked" pending={false} onConfirm={vi.fn()} />
      </MemoryRouter>,
    )

    const issue = screen.getByRole('listitem', { name: 'EVIDENCE_REFERENCE_MISSING' })
    expect(within(issue).getByRole('link', { name: '证据图谱' })).toHaveAttribute('href', '/tasks/task-1/artifacts?artifact=evidence_map')
    expect(within(issue).getByRole('link', { name: '查看相关论断' })).toHaveAttribute('href', '/tasks/task-1/evidence?reportVersion=2&claim=claim-1')
    expect(within(issue).getByRole('link', { name: '证据 E01 · 原始实验论文（表 2）' })).toHaveAttribute('href', '/tasks/task-1/evidence?reportVersion=2&evidence=ev-missing&relationship=gap')
    expect(within(issue).queryByText('claim-1')).not.toBeInTheDocument()
    expect(within(issue).queryByText('ev-missing')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '确认报告版本 2' })).toBeDisabled()
    expect(screen.getByText('存在关键质量问题，不能确认。')).toBeInTheDocument()
  })

  it('does not call a non-deterministic evaluation passed', () => {
    render(<MemoryRouter><QualityGatePanel taskId="task-1" reportVersion={2} evaluation={{ ...evaluation, blocking_issues: [], deterministic_gate_passed: false }} /></MemoryRouter>)

    expect(screen.getByText('确定性门禁未通过')).toBeInTheDocument()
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

describe('QualityGatePanel keys', () => {
  it('does not warn about duplicate keys when issues share a code', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {})
    const dup = { ...evaluation.non_blocking_issues[0] }
    render(<MemoryRouter><QualityGatePanel taskId="task-1" evaluation={{ ...evaluation, blocking_issues: [evaluation.blocking_issues[0], evaluation.blocking_issues[0]], non_blocking_issues: [dup, dup], evaluator_warnings: ['w', 'w'] }} /></MemoryRouter>)
    const keyWarnings = error.mock.calls.filter((call) => String(call[0]).includes('same key'))
    error.mockRestore()
    expect(keyWarnings).toHaveLength(0)
  })
})

describe('plain language', () => {
  it('summarizes a blocker in plain language and a clear pass', () => {
    const blocked = gateVerdict({
      ...evaluation,
      blocking_issues: [{ code: 'REPRODUCTION_RUN_LOG_REQUIRED', message: 'RAW', blocking: true, artifact_type: null, claim_id: null, evidence_id: null }],
    })
    expect(blocked).toContain('缺少复现运行记录')
    expect(blocked).not.toContain('REPRODUCTION')
    expect(gateVerdict({
      ...evaluation,
      blocking_issues: [],
      non_blocking_issues: [],
      evaluator_warnings: [],
      deterministic_gate_passed: true,
    })).toBe('通过质量检查，可以确认')
  })

  it('keeps the raw code inside technical details', () => {
    render(<MemoryRouter><QualityGatePanel taskId="task-1" evaluation={{
      ...evaluation,
      blocking_issues: [{ code: 'REPRODUCTION_RUN_LOG_REQUIRED', message: 'Need a run log.', blocking: true, artifact_type: null, claim_id: null, evidence_id: null }],
    }} /></MemoryRouter>)

    expect(screen.getByText('缺少复现运行记录')).toBeInTheDocument()
    const details = screen.getByText('REPRODUCTION_RUN_LOG_REQUIRED').closest('details')
    expect(details).toHaveClass('mo-gate-tech')
    expect(within(details as HTMLElement).getByText('Need a run log.')).toBeInTheDocument()
  })

  it('uses the fallback title for an unknown code', () => {
    render(<MemoryRouter><QualityGatePanel taskId="task-1" evaluation={{
      ...evaluation,
      blocking_issues: [{ code: 'FOO_BAR_BAZ', message: 'Unknown gate.', blocking: true, artifact_type: null, claim_id: null, evidence_id: null }],
      non_blocking_issues: [],
      evaluator_warnings: [],
    }} /></MemoryRouter>)

    expect(screen.getByText('有一项质量检查未通过')).toBeInTheDocument()
    expect(screen.getByText('FOO_BAR_BAZ').closest('details')).toHaveClass('mo-gate-tech')
  })

  it('runs a recheck from a narrative gap', async () => {
    const onRecheck = vi.fn()
    render(<MemoryRouter><QualityGatePanel taskId="task-1" onRecheck={onRecheck} evaluation={{
      ...evaluation,
      blocking_issues: [{ code: 'NARRATIVE_SECTION_MISSING', message: 'A section is missing.', blocking: true, artifact_type: null, claim_id: null, evidence_id: null }],
    }} /></MemoryRouter>)

    await userEvent.click(screen.getByRole('button', { name: '按最新规则复检' }))
    expect(onRecheck).toHaveBeenCalled()
  })
})
