import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { KernelApproval } from '@/api/kernel'

import { KernelApprovalCard } from './KernelApprovalDialog'

const base: KernelApproval = {
  id: 'a1', session_id: 's', tool: 'bash', call_id: 'c1', kind: 'network',
  reason: 'network access to non-whitelisted hosts: example.com',
  detail: { network: ['example.com'], command: 'curl https://example.com' }, asked_at: 0,
}

describe('KernelApprovalCard', () => {
  it('shows tool, reason, command and hosts; answers once', () => {
    const onAnswer = vi.fn()
    render(<KernelApprovalCard approval={base} onAnswer={onAnswer} />)
    expect(screen.getByText('bash')).toBeInTheDocument()
    expect(screen.getByText(/non-whitelisted hosts/)).toBeInTheDocument()
    expect(screen.getByLabelText('将要执行的命令')).toHaveTextContent('curl https://example.com')
    expect(screen.getByText('example.com')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '允许一次' }))
    fireEvent.click(screen.getByRole('button', { name: '拒绝' }))
    expect(onAnswer.mock.calls).toEqual([['allowed-once'], ['rejected']])
  })

  it('explains escalation retry', () => {
    render(<KernelApprovalCard approval={{ ...base, kind: 'escalation', detail: { command: 'pip install x' } }} onAnswer={() => {}} />)
    expect(screen.getByText(/重试一次/)).toBeInTheDocument()
  })
})
