import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'
import type { ReproRun } from '@/api/repro'
import { MOError } from '@/api/client'

const state = vi.hoisted(() => ({ submit: vi.fn(), receipt: vi.fn() }))
vi.mock('@/api/repro', () => ({
  useReviseReproDesign: () => ({ mutateAsync: state.submit }),
  getReproRequestReceipt: state.receipt,
}))
import { ReproDesignEditor } from './ReproDesignEditor'

const run = { id: 'r1', plan: { version: 1, hash: 'hash1', experiment_design: {
  objective: '核对样本量', total_samples: 100, held_out_samples: 20,
} }, allowed_actions: ['revise_design'] } as ReproRun
beforeEach(() => { state.submit.mockReset(); state.receipt.mockReset() })

it.each([503, 409])('retains field edits after save %s', async (status) => {
  state.submit.mockRejectedValue(new MOError(status, 'failure', 'private details'))
  render(<MemoryRouter><ReproDesignEditor run={run} /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText('留出样本数'), { target: { value: '25' } })
  fireEvent.click(screen.getByRole('button', { name: '生成修订计划' }))
  await screen.findByRole('alert')
  expect(screen.getByLabelText('留出样本数')).toHaveValue(25)
  expect(screen.queryByText('private details')).toBeNull()
})

it('checks before retrying the same request and keeps edits typed during an unknown save', async () => {
  state.submit.mockRejectedValueOnce(new MOError(0, 'timeout', 'private'))
  state.receipt.mockResolvedValue({ receipt: null })
  state.submit.mockResolvedValueOnce({ id: 'r2', status: 'awaiting_approval' })
  render(<MemoryRouter><ReproDesignEditor run={run} /></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: '生成修订计划' }))
  await screen.findByRole('alert')
  fireEvent.change(screen.getByLabelText('实验目标'), { target: { value: '新的本地草稿' } })
  expect(screen.queryByRole('button', { name: '重试原请求' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '核对修订结果' }))
  fireEvent.click(await screen.findByRole('button', { name: '重试原请求' }))
  await screen.findByRole('link', { name: '打开新尝试并审阅计划' })
  expect(state.receipt).toHaveBeenCalledOnce()
  expect(state.submit.mock.calls[1][0]).toEqual(state.submit.mock.calls[0][0])
  expect(screen.getByLabelText('实验目标')).toHaveValue('新的本地草稿')
  expect(screen.getByText(/新计划仍需批准/)).toBeTruthy()
})

it('does not erase a newer draft when a late response arrives', async () => {
  let finish!: (run: unknown) => void
  state.submit.mockImplementation(() => new Promise((resolve) => { finish = resolve }))
  render(<MemoryRouter><ReproDesignEditor run={run} /></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: '生成修订计划' }))
  fireEvent.change(screen.getByLabelText('实验目标'), { target: { value: '保留我' } })
  await act(async () => finish({ id: 'r2', status: 'awaiting_approval' }))
  expect(screen.getByLabelText('实验目标')).toHaveValue('保留我')
})

it('loads and explicitly adopts a changed plan binding without overwriting local fields', async () => {
  state.submit.mockRejectedValue(new MOError(409, 'PLAN_MISMATCH', 'private'))
  state.receipt.mockResolvedValue({ receipt: null })
  const refresh = vi.fn().mockResolvedValue(undefined)
  const view = render(<MemoryRouter><ReproDesignEditor run={run} onRefresh={refresh} /></MemoryRouter>)
  fireEvent.change(screen.getByLabelText('实验目标'), { target: { value: '保留字段' } })
  fireEvent.click(screen.getByRole('button', { name: '生成修订计划' }))
  await screen.findByRole('alert')
  fireEvent.click(screen.getByRole('button', { name: '核对修订结果' }))
  await screen.findByRole('button', { name: '重试原请求' })
  fireEvent.click(screen.getByRole('button', { name: '载入当前计划（保留草稿）' }))
  await act(async () => undefined)
  expect(refresh).toHaveBeenCalledOnce()
  view.rerender(<MemoryRouter><ReproDesignEditor run={{ ...run, plan: { ...run.plan!, hash: 'hash2', version: 2 } }} onRefresh={refresh} /></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: '使用当前版本修订保留的草稿' }))
  fireEvent.click(screen.getByRole('button', { name: '生成修订计划' }))
  await act(async () => undefined)
  expect(state.submit.mock.lastCall?.[0].input).toMatchObject({ plan_hash: 'hash2', plan_version: 2, experiment_design: { objective: '保留字段' } })
})
