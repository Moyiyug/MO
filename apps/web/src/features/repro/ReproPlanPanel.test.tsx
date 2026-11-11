import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

import type { ReproRun } from '@/api/repro'

const approve = vi.fn()
const execute = vi.fn()
const revise = vi.fn()
vi.mock('@/api/repro', () => ({
  useApproveReproPlan: () => ({ mutate: approve, isPending: false }),
  useExecuteRepro: () => ({ mutate: execute, isPending: false }),
  useReviseReproEnvironment: () => ({ mutate: revise, isPending: false }),
}))

import { ReproPlanPanel } from './ReproPlanPanel'

const run = {
  id: 'r1', status: 'awaiting_approval', mode: 'reproduce',
  plan: { version: 1, hash: 'reviewed-hash', target: null, authorization: {}, blockers: [] },
} as unknown as ReproRun

beforeEach(() => { approve.mockClear(); execute.mockClear(); revise.mockClear() })

it('binds approval to the displayed plan without starting execution', () => {
  render(<ReproPlanPanel run={run} />)
  fireEvent.click(screen.getByRole('button', { name: '批准此计划' }))
  expect(approve).toHaveBeenCalledWith({ id: 'r1', input: { plan_version: 1, plan_hash: 'reviewed-hash' } })
  expect(execute).not.toHaveBeenCalled()
  expect(screen.queryByRole('button', { name: '开始执行' })).toBeNull()
})

it('offers explicit execution only after server approval', () => {
  render(<ReproPlanPanel run={{ ...run, status: 'approved' }} />)
  fireEvent.click(screen.getByRole('button', { name: '开始执行' }))
  expect(execute).toHaveBeenCalledWith({ id: 'r1', input: { plan_version: 1, plan_hash: 'reviewed-hash' } })
  expect(approve).not.toHaveBeenCalled()
})

it('keeps historical and blocked plans read only', () => {
  render(<ReproPlanPanel run={{ ...run, readonly: true, status: 'interrupted' }} />)
  expect(screen.queryByRole('button')).toBeNull()
  expect(screen.getByText(/运行已中断/)).toBeTruthy()
})

it('shows the directory, expected exit and environment before approval', () => {
  render(<ReproPlanPanel run={{ ...run, plan: {
    ...run.plan!, environment: { python: { executable: 'python', version: '3.13' } },
    target: { kind: 'test_suite', description: 'negative test', argv: ['python', 'check.py'], cwd: 'tests',
      source_ref: 'README.md', source_files: ['README.md'], expected_exit_code: 3, stdout_regex: 'expected' },
  } }} />)
  expect(screen.getByText(/工作目录：tests · 预期退出码：3/)).toBeTruthy()
  expect(screen.getByText(/Python 3.13/)).toBeTruthy()
})

it('requests a reviewed environment revision without approving or executing it', () => {
  const onRevised = vi.fn()
  render(<ReproPlanPanel run={{ ...run, status: 'needs_user', can_revise_environment: true }} onRevised={onRevised} />)
  fireEvent.click(screen.getByRole('button', { name: '使用工作区环境生成新版计划' }))
  expect(revise).toHaveBeenCalledWith({ id: 'r1', input: { plan_version: 1, plan_hash: 'reviewed-hash' } }, { onSuccess: onRevised })
  expect(approve).not.toHaveBeenCalled()
  expect(execute).not.toHaveBeenCalled()
})
