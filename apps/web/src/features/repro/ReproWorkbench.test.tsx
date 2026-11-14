import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'

const state = vi.hoisted(() => ({ logData: undefined as string | undefined, receipt: vi.fn(), continueAction: vi.fn(), decide: vi.fn(), refetch: vi.fn(), approvals: vi.fn(() => ({})), runError: undefined as Error | undefined, run: {
  id: 'r1', project_id: 'p1', title: '保存的示例', repo_url: 'source:s1', paper_ref: null,
  status: 'done', stage: 'report', mode: 'reproduce', readonly: true, pending_questions: [],
  verdict: 'reproduced', verification: { target_verified: true, kind: 'readme_example' },
  report_md: '# 示例已验证', unavailable_evidence: ['step1'], evidence_notice: '日志已缺失，保留原报告。',
  steps: [{ id: 'step1', stage: 'smoke', status: 'verified', command: 'python check.py',
    observations: [{ id: 'obs1', metric: 'recall', value: 0.93, unit: 'number', line: 1 }] }],
  active_s: 0, observed_at: '', timer_running: false,
} }))
vi.mock('@/api/repro', () => ({
  ACTIVE: ['pending', 'preparing', 'running'], useReproRun: () => ({ data: state.runError ? undefined : state.run, error: state.runError, refetch: state.refetch }),
  useAnswerRepro: () => ({}), useCancelRepro: () => ({}), useContinueRepro: () => ({ mutate: state.continueAction }),
  reproBundleUrl: () => '/bundle', reproLogUrl: () => '/log',
  useReproLog: () => ({ data: state.logData }),
  getReproRequestReceipt: state.receipt,
}))
vi.mock('@/api/kernel', () => ({
  useAnswerKernelApproval: () => ({
    mutateAsync: (input: unknown) => new Promise<void>((resolve, reject) => {
      state.decide(input, { onSuccess: resolve, onError: reject })
    }),
  }),
  useKernelApprovals: state.approvals,
  useKernelEnabled: () => ({ data: true }),
}))
vi.mock('./ReproPlanPanel', () => ({ ReproPlanPanel: () => null }))
import { ReproWorkbench } from './ReproWorkbench'
import { MOError } from '@/api/client'
import { KernelApprovalDialog } from '@/features/kernel/KernelApprovalDialog'
import { useApprovalDecisionUi } from '@/stores/approvalDecisionUiStore'

beforeEach(() => useApprovalDecisionUi.setState(useApprovalDecisionUi.getInitialState()))

it('keeps repeated cached deep-line jumps focused below sticky navigation after all reveal work settles', async () => {
  const original = state.run
  const observation = { id: 'o', step_id: 'old', metric: 'recall', value: 80, unit: 'percent', stream: 'stdout', line: 40 }
  state.logData = Array.from({ length: 45 }, (_, index) => `line ${index + 1}`).join('\n')
  state.run = { ...original, readonly: false, unavailable_evidence: [], steps: [{ id: 'old', seq: 1, stage: 'experiment', command: 'python compare.py', status: 'verified', verified: true, observations: [observation] }],
    target_metrics: [{ metric: 'recall', paper: 90, ours: 80, unit: 'percent', evidence: observation }] } as unknown as typeof original
  try {
    const view = render(<MemoryRouter><main><ReproWorkbench runId="r1" /></main></MemoryRouter>)
    const main = view.container.querySelector<HTMLElement>('.repro-workbench-content')!
    const nav = view.container.querySelector('.repro-workbench-navigation')!
    vi.spyOn(main, 'getBoundingClientRect').mockReturnValue({ top: 0 } as DOMRect)
    vi.spyOn(nav, 'getBoundingClientRect').mockReturnValue({ height: 140 } as DOMRect)
    fireEvent.click(screen.getByRole('link', { name: '日志第 40 行' }))
    const line = document.getElementById('repro-step-old-stdout-line-40')!
    vi.spyOn(line, 'getBoundingClientRect').mockImplementation(() => ({ top: 1400 - main.scrollTop } as DOMRect))
    await waitFor(() => { expect(line).toHaveFocus(); expect(line.getBoundingClientRect().top).toBe(16) })
    fireEvent.click(screen.getByRole('tab', { name: '结果与证据' }))
    fireEvent.click(screen.getByRole('link', { name: '日志第 40 行' }))
    await waitFor(() => { expect(line).toHaveFocus(); expect(line.getBoundingClientRect().top).toBe(16) })
    await act(async () => { await new Promise<void>((resolve) => requestAnimationFrame(() => resolve())) })
    expect(line).toHaveFocus()
    expect(line.getBoundingClientRect().top).toBe(16)
  } finally { state.run = original; state.logData = undefined; vi.restoreAllMocks() }
})

it('opens an old repeated step from a direct hash below sticky navigation', async () => {
  const original = state.run
  const step = { id: 'early', seq: 1, stage: 'experiment', status: 'verified', verified: true, command: 'python compare.py', started: 0 }
  state.run = { ...original, steps: [step, { ...step, id: 'late', seq: 2 }] } as unknown as typeof original
  try {
    const view = render(<MemoryRouter initialEntries={['/repro/r1#repro-step-early']}><main><ReproWorkbench runId="r1" /></main></MemoryRouter>)
    const main = view.container.querySelector<HTMLElement>('.repro-workbench-content')!
    const nav = view.container.querySelector('.repro-workbench-navigation')!
    const early = document.getElementById('repro-step-early')!
    vi.spyOn(main, 'getBoundingClientRect').mockReturnValue({ top: 0 } as DOMRect)
    vi.spyOn(nav, 'getBoundingClientRect').mockReturnValue({ height: 140 } as DOMRect)
    vi.spyOn(early, 'getBoundingClientRect').mockImplementation(() => ({ top: 400 - main.scrollTop } as DOMRect))
    await waitFor(() => {
      expect(screen.getByRole('tab', { name: '运行记录' })).toHaveAttribute('aria-selected', 'true')
      expect(early).toBeVisible()
      expect(early).toHaveFocus()
      expect(early.getBoundingClientRect().top).toBe(16)
    })
    expect(early.closest('details')).toHaveAttribute('open')
  } finally { state.run = original; vi.restoreAllMocks() }
})

it.each(['current', 'multi'])('reveals the safe %s decision below sticky navigation without changing ordinary tab restoration', async (kind) => {
  const original = state.run
  state.run = { ...original, status: 'needs_user', readonly: false, pending_questions: [{ id: 'reveal', kind: 'text', topic: 'other', question: '补充运行条件', options: [] }] } as unknown as typeof original
  if (kind === 'multi') state.approvals.mockReturnValue({ data: [{ id: 'long-permission', tool: 'bash', kind: 'tool', detail: {} }] })
  try {
    const view = render(<MemoryRouter><main><ReproWorkbench runId="r1" /></main></MemoryRouter>)
    const main = view.container.querySelector<HTMLElement>('.repro-workbench-content')!
    const nav = view.container.querySelector('.repro-workbench-navigation')!
    const question = document.getElementById('repro-pending-questions')!
    vi.spyOn(main, 'getBoundingClientRect').mockReturnValue({ top: 0 } as DOMRect)
    vi.spyOn(nav, 'getBoundingClientRect').mockReturnValue({ top: 0, bottom: 140, height: 140 } as DOMRect)
    const questionOffset = kind === 'current' ? 320 : 1300
    vi.spyOn(question, 'getBoundingClientRect').mockImplementation(() => ({ top: questionOffset - main.scrollTop } as DOMRect))
    if (kind === 'current') {
      main.scrollTop = 1100
      fireEvent.click(screen.getByRole('tab', { name: '运行记录' }))
      await waitFor(() => expect(main.scrollTop).toBe(0))
      fireEvent.click(screen.getByRole('tab', { name: '概览' }))
      await waitFor(() => expect(main.scrollTop).toBe(1100))
      fireEvent.click(screen.getByRole('tab', { name: '运行记录' }))
      await waitFor(() => expect(main.scrollTop).toBe(0))
      fireEvent.click(screen.getByRole('button', { name: '查看当前操作' }))
    } else fireEvent.click(screen.getByRole('link', { name: '补充信息' }))
    await waitFor(() => {
      expect(question).toHaveFocus()
      expect(question.getBoundingClientRect().top).toBeGreaterThanOrEqual(16)
      expect(question.getBoundingClientRect().top).toBeLessThan(300)
    })
  } finally { state.run = original; state.approvals.mockReturnValue({}); vi.restoreAllMocks() }
})

it.each(['pending', 'preparing', 'awaiting_approval', 'approved', 'running', 'needs_user', 'blocked', 'failed', 'interrupted', 'stale', 'done'])('selects the first reading panel from %s and preserves later choices', (status) => {
  const original = state.run
  state.run = { ...original, status, readonly: false }
  try {
    const view = render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    expect(screen.getByRole('tab', { name: status === 'done' ? '结果与证据' : '概览' })).toHaveAttribute('aria-selected', 'true')
    fireEvent.click(screen.getByRole('tab', { name: '运行记录' }))
    state.run = { ...state.run, status: 'needs_user' }
    view.rerender(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    expect(screen.getByRole('tab', { name: '运行记录' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel', { name: '运行记录' })).toBeVisible()
  } finally { state.run = original }
})

it('keeps secret question drafts mounted across tabs and focuses only the explicitly opened question region', async () => {
  const original = state.run
  state.run = { ...original, status: 'needs_user', readonly: false, pending_questions: [{ id: 'secret', kind: 'secret', topic: 'credential', question: '本轮凭据', options: [] }] } as unknown as typeof original
  try {
    render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    const input = screen.getByLabelText('本轮凭据')
    expect(screen.queryByRole('link', { name: '补充信息' })).toBeNull()
    expect(screen.getByRole('heading', { name: '补充信息' })).toBeVisible()
    fireEvent.change(input, { target: { value: 'ephemeral-only' } })
    fireEvent.click(screen.getByRole('tab', { name: '运行记录' }))
    expect(input).not.toBeVisible()
    expect(screen.getByRole('button', { name: '查看当前操作' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '查看当前操作' }))
    await waitFor(() => expect(document.getElementById('repro-pending-questions')).toHaveFocus())
    expect(screen.getByLabelText('本轮凭据')).toBe(input)
    expect(input).toHaveValue('ephemeral-only')
    expect(screen.getByRole('button', { name: '提交回答并继续' })).not.toHaveFocus()
  } finally { state.run = original }
})

it('returns to the actual history query and supports keyboard tab navigation', () => {
  render(<MemoryRouter initialEntries={[{ pathname: '/repro/r1', state: { reproHistoryHref: '/repro?view=history&q=target&status=done' } }]}><ReproWorkbench runId="r1" /></MemoryRouter>)
  expect(screen.getByRole('link', { name: '返回历史' })).toHaveAttribute('href', '/repro?view=history&q=target&status=done')
  const results = screen.getByRole('tab', { name: '结果与证据' })
  expect(results).toHaveAttribute('aria-selected', 'true')
  fireEvent.keyDown(results, { key: 'ArrowRight' })
  expect(screen.getByRole('tab', { name: '概览' })).toHaveFocus()
  expect(screen.getByRole('tab', { name: '概览' })).toHaveAttribute('aria-selected', 'true')
})

it('allows shortening a 10001-character rejected continuation with a fresh request id', async () => {
  const originalRun = state.run
  state.run = { ...originalRun, readonly: false, allowed_actions: ['continue'] } as typeof originalRun
  try {
    render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    const draft = screen.getByLabelText('继续指示')
    const tooLong = '字'.repeat(10001)
    fireEvent.change(draft, { target: { value: tooLong } })
    fireEvent.click(screen.getByRole('button', { name: '继续' }))
    const original = state.continueAction.mock.lastCall?.[0]
    expect(original.input.text).toHaveLength(10001)
    act(() => state.continueAction.mock.lastCall?.[1].onError(new MOError(422, 'INVALID_REQUEST', 'private validation input')))
    expect(draft).toHaveValue(tooLong)
    fireEvent.change(draft, { target: { value: '修正后的说明' } })
    fireEvent.click(screen.getByRole('button', { name: '继续' }))
    const corrected = state.continueAction.mock.lastCall?.[0]
    expect(corrected.input.client_request_id).not.toBe(original.input.client_request_id)
    expect(corrected.input.text).toBe('修正后的说明')
    act(() => state.continueAction.mock.lastCall?.[1].onSuccess({ ...state.run, request_receipt: {
      request_id: corrected.input.client_request_id, action: 'continue', source_run_id: 'r1', run_id: 'r1', round: 1,
    } }))
    expect(draft).toHaveValue('')
    expect(state.receipt).not.toHaveBeenCalled()
  } finally { state.run = originalRun; state.continueAction.mockClear(); state.receipt.mockReset() }
})

it.each([false, true])('reconciles immutable continuation retries without unlocking a prior unknown result (%s)', async (retryRejects) => {
  const original = state.run
  state.run = { ...original, readonly: false, allowed_actions: ['continue'] } as typeof original
  state.receipt.mockResolvedValue({ receipt: null })
  state.refetch.mockResolvedValue({ data: state.run })
  try {
    render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    fireEvent.change(screen.getByLabelText('继续指示'), { target: { value: '原始请求' } })
    fireEvent.click(screen.getByRole('button', { name: '继续' }))
    const submitted = state.continueAction.mock.lastCall?.[0]
    expect(submitted.input.client_request_id).toBeTruthy()
    act(() => state.continueAction.mock.lastCall?.[1].onError(new MOError(0, 'timeout', 'private')))
    fireEvent.change(screen.getByLabelText('继续指示'), { target: { value: '新的草稿' } })
    fireEvent.click(screen.getByRole('tab', { name: '运行记录' }))
    fireEvent.click(screen.getByRole('tab', { name: '概览' }))
    expect(screen.getByRole('button', { name: '继续' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: '核对运行状态' }))
    fireEvent.click(await screen.findByRole('button', { name: '重试原请求' }))
    if (retryRejects) {
      act(() => state.continueAction.mock.lastCall?.[1].onError(new MOError(422, 'INVALID_REQUEST', 'private')))
      expect(screen.getByRole('button', { name: '继续' })).toBeDisabled()
      expect(screen.queryByRole('button', { name: '重试原请求' })).toBeNull()
      fireEvent.click(screen.getByRole('button', { name: '核对运行状态' }))
      fireEvent.click(await screen.findByRole('button', { name: '重试原请求' }))
    }
    expect(state.receipt).toHaveBeenCalledWith('r1', submitted.input.client_request_id)
    expect(state.continueAction.mock.lastCall?.[0]).toEqual(submitted)
    act(() => state.continueAction.mock.lastCall?.[1].onSuccess({ ...state.run, request_receipt: {
      request_id: submitted.input.client_request_id, action: 'continue', source_run_id: 'r1', run_id: 'r1', round: 1,
    } }))
    expect(screen.getByLabelText('继续指示')).toHaveValue('新的草稿')
  } finally { state.run = original; state.continueAction.mockClear(); state.receipt.mockReset() }
})

it.each([0, 409])('keeps permission status %s locked when the dialog takes over from the workbench', async (status) => {
  const originalRun = state.run
  const approval = { id: `handoff-${status}`, session_id: 'handoff-session', tool: 'bash', kind: 'tool', detail: {} }
  state.run = { ...originalRun, session_id: approval.session_id } as typeof originalRun
  const refetch = vi.fn().mockResolvedValue({ data: [approval] })
  state.approvals.mockReturnValue({ data: [approval], refetch })
  try {
    const view = render(<MemoryRouter><ReproWorkbench runId="r1" /><KernelApprovalDialog /></MemoryRouter>)
    fireEvent.click(screen.getByRole('tab', { name: '概览' }))
    fireEvent.click(screen.getByRole('button', { name: '允许一次' }))
    const finishDecision = () => state.decide.mock.lastCall?.[1].onError(new MOError(status, 'failure', 'private details'))
    if (status === 409) await act(async () => finishDecision())

    view.rerender(<MemoryRouter>{null}<KernelApprovalDialog /></MemoryRouter>)
    const allow = screen.getByRole('button', { name: '允许一次' })
    expect(allow).toBeDisabled()
    if (status === 0) await act(async () => finishDecision())
    expect(allow).toBeDisabled()
    fireEvent.click(allow)
    expect(state.decide).toHaveBeenCalledOnce()
    expect(refetch).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: '核对许可状态' }))
    await screen.findByText(status === 0 ? '服务仍在等待决定。可以重新选择。' : '服务仍列出该许可，但原决定已失效，请等待状态更新。')
    expect(refetch).toHaveBeenCalledOnce()
    expect(state.decide).toHaveBeenCalledOnce()
    if (status === 0) expect(allow).toBeEnabled()
    else expect(allow).toBeDisabled()
  } finally {
    state.run = originalRun
    state.approvals.mockReturnValue({})
    state.decide.mockClear()
  }
})

it.each([0, 404, 409])('preserves the first permission lock when a second decision succeeds after status %s', async (status) => {
  const approvals = ['a1', 'a2'].map((id) => ({ id, session_id: undefined, tool: 'bash', kind: 'tool', detail: {} }))
  const refetch = vi.fn()
    .mockRejectedValueOnce(new MOError(503, 'failure', 'private details'))
    .mockResolvedValueOnce({ data: [approvals[0]] })
  state.approvals.mockReturnValue({ data: approvals, refetch })
  try {
    render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    fireEvent.click(screen.getByRole('tab', { name: '概览' }))
    const [first, second] = screen.getAllByRole('button', { name: '允许一次' })
    expect(screen.getByRole('link', { name: '查看待处理许可（2）' })).toHaveAttribute('href', '#repro-permission-a1')
    fireEvent.click(first)
    await act(async () => state.decide.mock.lastCall?.[1].onError(new MOError(status, 'failure', 'private details')))
    expect(first).toBeDisabled()
    fireEvent.click(screen.getByRole('tab', { name: '运行记录' }))
    fireEvent.click(screen.getByRole('tab', { name: '概览' }))
    expect(first).toBeDisabled()
    fireEvent.click(second)
    expect(state.decide.mock.lastCall?.[0]).toEqual({ id: 'a2', outcome: 'allowed-once' })
    await act(async () => state.decide.mock.lastCall?.[1].onSuccess())
    expect(first).toBeDisabled()
    fireEvent.click(first)
    expect(state.decide).toHaveBeenCalledTimes(2)
    fireEvent.click(screen.getByRole('button', { name: '核对许可状态' }))
    await screen.findByText('许可读取失败，状态暂未同步。')
    expect(first).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: '核对许可状态' }))
    await screen.findByText(status === 0 ? '服务仍在等待决定。可以重新选择。' : '服务仍列出该许可，但原决定已失效，请等待状态更新。')
    expect(refetch).toHaveBeenCalledTimes(2)
    expect(state.decide).toHaveBeenCalledTimes(2)
    if (status === 0) {
      fireEvent.click(first)
      expect(state.decide.mock.lastCall?.[0].id).toBe('a1')
      expect(state.decide).toHaveBeenCalledTimes(3)
    } else expect(first).toBeDisabled()
  } finally {
    state.approvals.mockReturnValue({})
    state.decide.mockClear()
  }
})

it.each([404, 503, 0])('distinguishes missing run details from a temporary read failure (%s)', (status) => {
  state.runError = new MOError(status, 'failure', 'private details')
  try {
    render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    expect(screen.queryByText('private details')).toBeNull()
    if (status === 404) {
      expect(screen.getByRole('alert')).toHaveTextContent('找不到这次复现')
      expect(screen.getByRole('link', { name: '返回复现列表' })).toHaveAttribute('href', '/repro')
      expect(screen.queryByRole('button', { name: '重新读取' })).toBeNull()
    } else {
      expect(screen.getByRole('alert')).toHaveTextContent('复现读取失败')
      fireEvent.click(screen.getByRole('button', { name: '重新读取' }))
      expect(state.refetch).toHaveBeenCalledOnce()
    }
  } finally {
    state.runError = undefined
    state.refetch.mockReset()
  }
})

it.each([503, 404, 409, 0])('checks current permissions before offering another decision after status %s', async (status) => {
  const approval = { id: 'a1', session_id: undefined, tool: 'bash', kind: 'tool', detail: {} }
  const refetch = vi.fn().mockResolvedValue({ data: [approval] })
  state.approvals.mockReturnValue({ data: [approval], refetch })
  try {
    render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    fireEvent.click(screen.getByRole('tab', { name: '概览' }))
    const allow = screen.getByRole('button', { name: '允许一次' })
    expect(screen.queryByRole('link', { name: '查看待处理许可' })).toBeNull()
    expect(screen.getAllByRole('heading', { name: '需要你的许可' })).toHaveLength(1)
    fireEvent.click(allow)
    await act(async () => state.decide.mock.lastCall?.[1].onError(new MOError(status, 'failure', 'private details')))
    expect(screen.getByRole('alert')).toHaveTextContent(
      status === 0 ? '结果待核对' : status === 503 ? '提交失败' : '已处理',
    )
    expect(allow).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: '核对许可状态' }))
    await waitFor(() => expect(refetch).toHaveBeenCalledOnce())
    expect(state.decide).toHaveBeenCalledOnce()
    if (status === 404 || status === 409) expect(allow).toBeDisabled()
    else expect(allow).toBeEnabled()
  } finally {
    state.approvals.mockReturnValue({})
    state.decide.mockClear()
  }
})

it.each([false, true])('retains the unknown draft while checking for a changed round (%s)', async (advanced) => {
  const original = state.run
  state.run = { ...original, readonly: false }
  state.refetch.mockResolvedValue({ data: { ...state.run, rounds: advanced ? 1 : 0 } })
  try {
    render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    const draft = screen.getByRole('textbox', { name: '继续指示' })
    fireEvent.change(draft, { target: { value: '补充运行条件' } })
    const submit = screen.getByRole('button', { name: '继续' })
    fireEvent.click(submit)
    act(() => state.continueAction.mock.lastCall?.[1].onError(new MOError(0, 'transport_timeout', 'private details')))
    expect(draft).toHaveValue('补充运行条件')
    expect(submit).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: '核对运行状态' }))
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(advanced ? '运行状态已变化' : '已核对运行状态'))
    expect(state.continueAction).toHaveBeenCalledOnce()
    expect(draft).toHaveValue('补充运行条件')
    if (advanced) expect(submit).toBeDisabled()
    else expect(submit).toBeEnabled()
  } finally {
    state.run = original
    state.refetch.mockReset()
    state.continueAction.mockClear()
  }
})

it('keeps the submitted continuation on a 503 and keeps a newer draft after a late success', () => {
  const original = state.run
  state.run = { ...original, readonly: false }
  try {
    render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    const draft = screen.getByRole('textbox', { name: '继续指示' })
    const originalDraft = '补充复现实验的限定条件。'.repeat(100)
    fireEvent.change(draft, { target: { value: originalDraft } })
    fireEvent.click(screen.getByRole('button', { name: '继续' }))
    act(() => state.continueAction.mock.lastCall?.[1].onError(new MOError(503, 'unavailable', 'private details')))
    expect(draft).toHaveValue(originalDraft)
    expect(screen.getByRole('alert')).toHaveTextContent('提交失败')
    fireEvent.click(screen.getByRole('button', { name: '继续' }))
    fireEvent.change(draft, { target: { value: '更新的草稿' } })
    act(() => state.continueAction.mock.lastCall?.[1].onSuccess(state.run))
    expect(draft).toHaveValue('更新的草稿')
  } finally {
    state.run = original
    state.continueAction.mockClear()
  }
})

it('offers a fresh permission read after a 503', () => {
  const refetch = vi.fn()
  state.approvals.mockReturnValue({ error: new MOError(503, 'unavailable', 'private details'), refetch })
  try {
    render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
    fireEvent.click(screen.getByRole('tab', { name: '概览' }))
    expect(screen.getByRole('alert')).toHaveTextContent('许可读取失败')
    fireEvent.click(screen.getByRole('button', { name: '重新读取许可' }))
    expect(refetch).toHaveBeenCalledOnce()
  } finally {
    state.approvals.mockReturnValue({})
  }
})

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


it('opens saved execution history when no conversation transcript was retained', () => {
  render(<MemoryRouter><ReproWorkbench runId="r1" /></MemoryRouter>)
  fireEvent.click(screen.getByRole('tab', { name: '运行记录' }))
  const history = screen.getByRole('region', { name: '执行步骤' })
  expect(history.querySelector('details')).toHaveAttribute('open')
  expect(screen.getByText('这条记录没有保存对话文本，执行命令与输出可在「执行步骤」中查看。')).toBeVisible()
  expect(screen.queryByText('尚无执行日志。')).toBeNull()
})
