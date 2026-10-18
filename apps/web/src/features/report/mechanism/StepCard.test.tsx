import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { MechanismStep, MechanismStepStatus, ReportEvidenceIndexItem } from '@/types'

import { StepCard } from './StepCard'

function step(status: MechanismStepStatus, extra: Partial<MechanismStep> = {}): MechanismStep {
  return {
    step_id: 'h1',
    order: 3,
    phase: 'query',
    title: '在每一层贪心找最近邻',
    what: '沿着当前层的边走到更近的点。',
    inputs: ['查询向量', '入口点'],
    outputs: ['本层最近的点'],
    why: '先在粗层缩小范围。',
    params: ['ef'],
    locations: [{ path: 'hnswlib/hnswalg.h', start_line: 245, end_line: 301, symbol: 'search', language: 'cpp' }],
    evidence_ids: ['ev-1'],
    status,
    note: status === 'confirmed' ? '入口层由参数决定。' : null,
    ...extra,
  }
}

const evidence = {
  evidence_id: 'ev-1',
  reader_ref: 'E12',
  excerpt: 'void searchBaseLayer() {\n  return nearest;\n}',
} as ReportEvidenceIndexItem

function renderCard(value: MechanismStep) {
  return render(<MemoryRouter>
    <StepCard step={value} evidenceById={new Map([['ev-1', evidence]])} taskId="task-1" reportVersion={2} section="method_comparison" />
  </MemoryRouter>)
}

describe('StepCard', () => {
  it('shows a text badge for each status', () => {
    const { rerender } = renderCard(step('confirmed'))
    expect(screen.getByText('● 已确认')).toBeInTheDocument()

    rerender(<MemoryRouter><StepCard step={step('unconfirmed')} taskId="task-1" reportVersion={2} section="method_comparison" /></MemoryRouter>)
    expect(screen.getByText('◌ 未确认')).toBeInTheDocument()
    expect(screen.getByRole('article')).toHaveAttribute('title', '按名称推断：虚函数/工厂，运行时可能走其它实现')
    expect(screen.getByRole('article')).toHaveClass('mo-mech-card--unconfirmed')

    rerender(<MemoryRouter><StepCard step={step('template')} taskId="task-1" reportVersion={2} section="method_comparison" /></MemoryRouter>)
    expect(screen.getByText('○ 仅定位')).toBeInTheDocument()
    expect(screen.getByRole('article')).toHaveClass('mo-mech-card--template')
  })

  it('hides the design reason when the step is only located', () => {
    renderCard(step('template'))
    expect(screen.queryByText(/为什么这样设计/)).not.toBeInTheDocument()
    expect(screen.getByText(/做什么/)).toBeInTheDocument()
  })

  it('scrolls to the named parameter card', async () => {
    const target = document.createElement('div')
    target.id = 'mech-param-ef'
    target.scrollIntoView = vi.fn()
    document.body.appendChild(target)
    renderCard(step('confirmed'))

    await userEvent.click(screen.getByRole('button', { name: 'ef' }))

    expect(target.scrollIntoView).toHaveBeenCalled()
    target.remove()
  })

  it('shows the evidence excerpt after expand', async () => {
    renderCard(step('confirmed'))

    expect(screen.queryByText(/searchBaseLayer/)).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: '展开' }))

    expect(screen.getByText(/searchBaseLayer/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '[E12]' })).toBeInTheDocument()
    expect(screen.getByText('hnswlib/hnswalg.h:L245-L301')).toBeInTheDocument()
  })

  it('does not show an evidence id that is missing from the index', () => {
    const missingId = 'ev-missing-not-on-the-page'
    render(<MemoryRouter>
      <StepCard step={step('confirmed', { evidence_ids: [missingId] })} evidenceById={new Map()} taskId="task-1" reportVersion={2} section="method_comparison" />
    </MemoryRouter>)
    expect(screen.queryByText(missingId)).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: '查看证据' })).toBeInTheDocument()
  })

  it('numbers the card by its figure row when given', () => {
    const { container } = render(<MemoryRouter><StepCard step={step('confirmed')} number={2} /></MemoryRouter>)
    expect(container.querySelector('.mo-mech-card-order')).toHaveTextContent('2')
  })
})
