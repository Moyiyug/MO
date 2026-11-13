import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, expect, it, vi } from 'vitest'
import type { ReproRun, ReproStep } from '@/api/repro'
import { ReproRunRecord } from './ReproRunRecord'
import { ReproResultView } from './ReproResultView'

const step = (id: string, value: number): ReproStep => ({ id, seq: value, stage: 'experiment', kind: 'command', command: 'python compare.py', status: 'verified', verified: true, started: 0,
  observations: [{ id: `obs-${id}`, step_id: id, metric: 'recall', value, unit: 'percent', stream: 'stdout', line: 2, log: { path: 'private', sha256: 'fixture' } }] })
const base = { id: 'run', title: 'test', project_id: 'p', repo_url: 'source:s', paper_ref: null, mode: 'reproduce', status: 'done', stage: 'report', verdict: 'partially_reproduced',
  rounds: 1, question_rounds: 0, pending_questions: [], started: 0, steps: [step('early', 80), step('late', 90)] } satisfies ReproRun
function record(run: ReproRun = base) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><ReproRunRecord run={run} onReveal={vi.fn()}>chronology</ReproRunRecord></QueryClientProvider>)
}
afterEach(() => vi.unstubAllGlobals())

it('makes singleton members reachable after an explicitly collapsed group splits without discarding readers or group choice', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('saved stderr\n')))
  const client = new QueryClient()
  const first = step('early', 1)
  const second = step('late', 2)
  const renderRecord = (steps: ReproStep[]) => <QueryClientProvider client={client}><ReproRunRecord run={{ ...base, steps }} onReveal={vi.fn()}>log</ReproRunRecord></QueryClientProvider>
  const view = render(renderRecord([first, second]))
  fireEvent.click(screen.getByText('执行步骤'))
  const toggle = screen.getByRole('button', { name: /2 次执行/ })
  fireEvent.click(toggle)
  const early = document.getElementById('repro-step-early')!
  const late = document.getElementById('repro-step-late')!
  fireEvent.click(within(early).getByRole('button', { name: '完整 stderr' }))
  expect(await screen.findByText('saved stderr')).toBeVisible()
  const reader = within(early).getByRole('region', { name: 'stderr 完整日志' })
  fireEvent.click(toggle)
  expect(early).not.toBeVisible()
  expect(late).not.toBeVisible()
  view.rerender(renderRecord([first, { ...second, status: 'failed', verified: false }]))
  expect(document.getElementById('repro-step-early')).toBe(early)
  expect(document.getElementById('repro-step-late')).toBe(late)
  expect(early).toBeVisible()
  expect(late).toBeVisible()
  expect(reader).toBeVisible()
  expect(screen.queryByRole('button', { name: /2 次执行/ })).toBeNull()
  view.rerender(renderRecord([first, second]))
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  expect(early).not.toBeVisible()
  fireEvent.click(toggle)
  expect(reader).toBeVisible()
})

it('retains a singleton reader and focus when matching steps arrive and complete', async () => {
  vi.stubGlobal('fetch', vi.fn().mockImplementation(() => Promise.resolve(new Response('stderr retained\n'))))
  const client = new QueryClient()
  const first = step('first', 1)
  const second = { ...step('second', 2), status: 'running' as const, verified: false }
  const renderRecord = (steps: ReproStep[]) => <QueryClientProvider client={client}><ReproRunRecord run={{ ...base, steps }} onReveal={vi.fn()}>log</ReproRunRecord></QueryClientProvider>
  const view = render(renderRecord([first]))
  fireEvent.click(screen.getByText('执行步骤'))
  fireEvent.click(screen.getByRole('button', { name: '完整 stderr' }))
  expect(await screen.findByText('stderr retained')).toBeVisible()
  const original = document.getElementById('repro-step-first')!
  const reader = within(original).getByRole('region', { name: 'stderr 完整日志' })
  const button = within(original).getByRole('button', { name: '完整 stderr' })
  button.focus()
  view.rerender(renderRecord([first, second]))
  expect(document.getElementById('repro-step-first')).toBe(original)
  view.rerender(renderRecord([first, { ...second, status: 'verified', verified: true }]))
  expect(document.getElementById('repro-step-first')).toBe(original)
  expect(reader).toBeVisible()
  expect(button).toHaveFocus()
  view.rerender(renderRecord([first, { ...second, status: 'verified', verified: true }, step('third', 3)]))
  expect(document.getElementById('repro-step-first')).toBe(original)
  expect(reader).toBeVisible()
  expect(button).toHaveFocus()
  const completed = [first, { ...second, status: 'verified' as const, verified: true }, step('third', 3)]
  const fourth = { ...step('fourth', 4), status: 'running' as const, verified: false }
  view.rerender(renderRecord([...completed, fourth]))
  const fourthNode = document.getElementById('repro-step-fourth')!
  const fourthButton = within(fourthNode).getByRole('button', { name: '完整 stderr' })
  fireEvent.click(fourthButton)
  expect(await within(fourthNode).findByText('stderr retained')).toBeVisible()
  const fourthReader = within(fourthNode).getByRole('region', { name: 'stderr 完整日志' })
  fourthButton.focus()
  for (const status of ['verified', 'failed'] as const) {
    view.rerender(renderRecord([...completed, { ...fourth, status, verified: status === 'verified' }]))
    expect(document.getElementById('repro-step-fourth')).toBe(fourthNode)
    expect(fourthReader).toBeVisible()
    expect(fourthButton).toHaveFocus()
  }
})

it('finishes cached evidence navigation on the exact deep line without a later parent step reveal', async () => {
  const client = new QueryClient()
  const text = Array.from({ length: 45 }, (_, index) => `line ${index + 1}`).join('\n')
  client.setQueryData(['repro', 'run', base.id, 'log', 'early', 'stdout'], text)
  const reveal = vi.fn((id: string) => document.getElementById(id)?.focus())
  const target = { step: 'early', stream: 'stdout' as const, line: 40, key: 1 }
  const renderRecord = (key: number) => <QueryClientProvider client={client}><ReproRunRecord run={base} target={{ ...target, key }} onReveal={reveal}>log</ReproRunRecord></QueryClientProvider>
  const view = render(renderRecord(1))
  await waitFor(() => expect(document.getElementById('repro-step-early-stdout-line-40')).toHaveFocus())
  reveal.mockClear()
  view.rerender(renderRecord(2))
  await waitFor(() => expect(reveal.mock.lastCall?.[0]).toBe('repro-step-early-stdout-line-40'))
  expect(document.getElementById('repro-step-early-stdout-line-40')).toHaveFocus()
})

it('keeps long step and permission histories mounted but closed until opened, preserving disclosure choice on polls', () => {
  const client = new QueryClient()
  const run = { ...base, steps: Array.from({ length: 20 }, (_, index) => ({ ...step(`step-${index}`, index + 1), command: `python case-${index}.py` })) }
  const renderRecord = (current: ReproRun) => <QueryClientProvider client={client}><ReproRunRecord run={current} onReveal={vi.fn()}>readable conversation output</ReproRunRecord></QueryClientProvider>
  const view = render(renderRecord(run))
  const steps = screen.getByText('执行步骤').closest('summary')
  const audit = screen.getByText('授权历史').closest('summary')
  expect(steps).not.toBeNull()
  expect(audit).not.toBeNull()
  expect(document.getElementById('repro-step-step-0')).not.toBeVisible()
  expect(screen.getByText('许可只针对当时的请求。允许一次不代表命令已经执行。')).not.toBeVisible()
  expect(screen.getByText('readable conversation output')).toBeVisible()
  fireEvent.click(steps!)
  fireEvent.click(audit!)
  const first = document.getElementById('repro-step-step-0')!
  expect(first).toBeVisible()
  view.rerender(renderRecord({ ...run, steps: [...run.steps, { ...step('new-step', 21), command: 'python new.py' }] }))
  expect(document.getElementById('repro-step-step-0')).toBe(first)
  expect(first).toBeVisible()
  expect(screen.getByText('许可只针对当时的请求。允许一次不代表命令已经执行。')).toBeVisible()
  fireEvent.click(steps!)
  expect(first).not.toBeVisible()
  expect(screen.getByText('readable conversation output')).toBeVisible()
})

it('retains each repeated step and metric behind an expandable group', () => {
  record()
  const early = document.getElementById('repro-step-early')!
  const late = document.getElementById('repro-step-late')!
  expect(early).not.toBeVisible()
  fireEvent.click(screen.getByText('执行步骤'))
  fireEvent.click(screen.getByText('2 次执行'))
  expect(early).toBeVisible()
  expect(late).toBeVisible()
  expect(within(early).getByText('80%')).toBeVisible()
  expect(within(late).getByText('90%')).toBeVisible()
})

it('opens both controlled streams for a failed step without observations and keeps failures explicit', async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(new Response('failed stdout\n', { status: 200 }))
    .mockResolvedValueOnce(new Response('private error', { status: 404 }))
    .mockResolvedValueOnce(new Response('', { status: 200 }))
  vi.stubGlobal('fetch', fetcher)
  record({ ...base, steps: [{ ...step('failure', 1), status: 'failed', verified: false, observations: [] }] })
  fireEvent.click(screen.getByText('执行步骤'))
  fireEvent.click(screen.getByRole('button', { name: '完整 stdout' }))
  expect(await screen.findByText('failed stdout')).toBeVisible()
  expect(fetcher.mock.calls[0][0]).toContain('/steps/failure/logs/stdout')
  fireEvent.click(screen.getByRole('button', { name: '完整 stderr' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('日志不可用或校验失败')
  expect(screen.queryByText('private error')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '重新读取日志' }))
  expect(await screen.findByText('日志已读取，内容为空。')).toBeVisible()
  expect(fetcher.mock.calls[1][0]).toContain('/steps/failure/logs/stderr')
})

it('keeps permission history and linked tool returns distinct from execution or verification claims', () => {
  record({ ...base, timeline: [
    { type: 'approval', approval_id: 'a', tool: 'run_and_verify', call_id: 'c', kind: 'tool', reason: 'Run once', detail: { command: 'python compare.py', effect: 'exec' }, ts: 1 },
    { type: 'approval_decided', approval_id: 'a', outcome: 'allowed-once', ts: 2 },
    { type: 'tool', call_id: 'c', name: 'run_and_verify', result: '{}', ts: 3 },
    { type: 'approval', approval_id: 'old', tool: 'fetch_asset', reason: 'legacy', ts: 4 },
    { type: 'approval_decided', approval_id: 'old', outcome: 'rejected', ts: 5 },
    { type: 'approval_decided', approval_id: 'orphan', outcome: 'allowed-once', ts: 6 },
  ] })
  const audit = screen.getByRole('region', { name: '授权历史' })
  expect(within(audit).getAllByText('允许一次')).toHaveLength(2)
  expect(within(audit).getByText('有工具返回记录；不等于验证通过。')).toBeInTheDocument()
  expect(within(audit).getByText('此请求已拒绝，未获执行授权。')).toBeInTheDocument()
  expect(within(audit).getAllByText('旧记录未保存授权对象')).toHaveLength(2)
  expect(within(audit).getByText('未找到关联工具返回记录，不能确认已执行。')).toBeInTheDocument()
})

it('does not let an example verification hide an incomplete overall conclusion', () => {
  render(<ReproResultView run={{ ...base, verification: { target_verified: true, kind: 'readme_example', step_id: 'late' } }} />)
  const result = screen.getByRole('region', { name: '验证结论与范围' })
  expect(within(result).getByText('示例已验证')).toBeVisible()
  expect(within(result).getByText('整体结论：部分验证')).toBeVisible()
})

it('does not claim unavailable historical metrics or target evidence are current verification', () => {
  render(<ReproResultView run={{ ...base, readonly: true, unavailable_evidence: ['early'], verification: { target_verified: true, kind: 'test_suite', step_id: 'early' },
    target_metrics: [{ metric: 'recall', paper: 90, ours: 80, unit: 'percent', within_tol: false, evidence: step('early', 80).observations![0] }] }} />)
  expect(screen.getByText('历史验证证据不可用')).toBeVisible()
  expect(screen.queryByText('目标测试已验证')).toBeNull()
  expect(screen.getByRole('table')).not.toHaveTextContent('80')
  const boundary = screen.getByRole('region', { name: '历史与证据边界' })
  expect(within(boundary).getAllByRole('status')).toHaveLength(1)
  expect(screen.queryByText(/流程结束、程序退出 0/)).toBeNull()
  expect(within(boundary).getByText(/不自动恢复旧进程/)).not.toBeVisible()
  fireEvent.click(within(boundary).getByText('查看证据说明'))
  expect(within(boundary).getByText(/不自动恢复旧进程/)).toBeVisible()
  expect(within(boundary).getByText(/无法重新核查/)).toBeVisible()
})

it('reveals a requested original line once, without polling stealing focus again', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('heading\nrecall 80\n')))
  const reveal = vi.fn()
  const client = new QueryClient()
  const run = { ...base, steps: [step('early', 80)] }
  const target = { step: 'early', stream: 'stdout' as const, line: 2, key: 1 }
  const view = render(<QueryClientProvider client={client}><ReproRunRecord run={run} target={target} onReveal={reveal}>log</ReproRunRecord></QueryClientProvider>)
  await waitFor(() => expect(reveal).toHaveBeenCalledWith('repro-step-early-stdout-line-2'))
  reveal.mockClear()
  view.rerender(<QueryClientProvider client={client}><ReproRunRecord run={{ ...run }} target={target} onReveal={reveal}>log</ReproRunRecord></QueryClientProvider>)
  expect(reveal).not.toHaveBeenCalled()
})
