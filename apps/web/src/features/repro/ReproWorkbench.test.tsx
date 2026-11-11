import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'

const state = vi.hoisted(() => ({ run: {
  id: 'r1', project_id: 'p1', title: '保存的示例', repo_url: 'source:s1', paper_ref: null,
  status: 'done', stage: 'report', mode: 'reproduce', readonly: true, pending_questions: [],
  verdict: 'reproduced', verification: { target_verified: true, kind: 'readme_example' },
  report_md: '# 示例已验证', unavailable_evidence: ['step1'], evidence_notice: '日志已缺失，保留原报告。',
} }))
vi.mock('@/api/repro', () => ({
  ACTIVE: ['pending', 'preparing', 'running'], useReproRun: () => ({ data: state.run }),
  useAnswerRepro: () => ({}), useCancelRepro: () => ({}), useContinueRepro: () => ({}),
  reproBundleUrl: () => '/bundle', reproLogUrl: () => '/log',
}))
vi.mock('@/api/kernel', () => ({ useAnswerKernelApproval: () => ({}), useKernelApprovals: () => ({ data: [] }) }))
vi.mock('@/features/kernel/inlineApprovals', () => ({ useInlineApprovalSession: () => undefined }))
vi.mock('./ReproPlanPanel', () => ({ ReproPlanPanel: () => null }))
import { ReproWorkbench } from './ReproWorkbench'

it('shows missing historical evidence without offering to rerun the historical process', () => {
  render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
  expect(screen.getByText('日志已缺失，保留原报告。')).toBeTruthy()
  expect(screen.getByText(/历史报告可读/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: '继续' })).toBeNull()
  expect(screen.getByRole('link', { name: '下载复现资料包' })).toBeTruthy()
  expect(screen.getAllByText('示例已验证').length).toBeGreaterThan(0)
})
