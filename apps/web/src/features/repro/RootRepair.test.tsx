import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

const calls: unknown[] = []
vi.mock('@/api/repro', () => ({
  useRootRepair: () => ({
    isPending: false,
    error: null,
    mutate: (input: { dry_run?: boolean; confirm?: boolean }, opts: { onSuccess: (r: unknown) => void }) => {
      calls.push(input)
      opts.onSuccess(input.dry_run ? { plan: ['icacls "D:\\ws" /save "b.acl"', 'icacls "D:\\ws" /grant "*S-1:(OI)(CI)F"'] } : { ok: true, message: '已修复' })
    },
  }),
}))

import { RootRepair } from './RootRepair'

describe('RootRepair', () => {
  it('shows the plan first and only repairs after explicit confirm', () => {
    render(<RootRepair path={'D:\\ws'} />)
    fireEvent.click(screen.getByTestId('repro-root-repair'))
    expect(calls).toEqual([{ path: 'D:\\ws', dry_run: true }])
    expect(screen.getByTestId('repro-root-repair-confirm').textContent).toContain('/grant')
    fireEvent.click(screen.getByTestId('repro-root-repair-go'))
    expect(calls[1]).toEqual({ path: 'D:\\ws', confirm: true })
    expect(screen.getByTestId('repro-root-repair-result').textContent).toBe('已修复')
  })
})
