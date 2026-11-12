import { act, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'

const state = vi.hoisted(() => ({ run: {
  id: 'r1', project_id: 'p1', title: '保存的示例', repo_url: 'source:s1', paper_ref: null,
  status: 'done', stage: 'report', mode: 'reproduce', readonly: true, pending_questions: [],
  verdict: 'reproduced', verification: { target_verified: true, kind: 'readme_example' },
  report_md: '# 示例已验证', unavailable_evidence: ['step1'], evidence_notice: '日志已缺失，保留原报告。',
  steps: [{ id: 'step1', stage: 'smoke', status: 'verified', command: 'python check.py',
    observations: [{ id: 'obs1', metric: 'recall', value: 0.93, unit: 'number', line: 1 }] }],
  active_s: 0, observed_at: '', timer_running: false,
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
  expect(screen.getByText('实测值未获得 · 日志文件已不可用')).toBeTruthy()
  expect(screen.queryByText(/recall = 0\.93/)).toBeNull()
  expect(screen.queryByRole('link', { name: '打开完整输出' })).toBeNull()
  expect(screen.getAllByText('示例已验证').length).toBeGreaterThan(0)
})

it('updates the projected timer until the server snapshot is five seconds old', () => {
  vi.useFakeTimers()
  const original = state.run
  state.run = { ...original, status: 'running', readonly: false, active_s: 10,
    observed_at: new Date().toISOString(), timer_running: true }
  const view = render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
  try {
    expect(screen.getByTestId('repro-round-time').textContent).toContain('10')
    act(() => vi.advanceTimersByTime(2000))
    expect(screen.getByTestId('repro-round-time').textContent).toContain('12')
    act(() => vi.advanceTimersByTime(4000))
    expect(screen.getByTestId('repro-round-time').textContent).toMatch(/15.*状态待同步/)
    state.run = { ...state.run, active_s: 17, observed_at: new Date().toISOString() }
    view.rerender(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    expect(screen.getByTestId('repro-round-time').textContent).toContain('17')
    expect(screen.getByTestId('repro-round-time').textContent).not.toContain('状态待同步')
    act(() => vi.advanceTimersByTime(2000))
    expect(screen.getByTestId('repro-round-time').textContent).toContain('19')
  } finally {
    view.unmount()
    state.run = original
    vi.useRealTimers()
  }
})
