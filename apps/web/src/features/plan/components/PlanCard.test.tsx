import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import type { PlanStep } from '@/types'

import { PlanCard } from './PlanCard'

const step: PlanStep = {
  id: 'step-1',
  node_id: 'repo_ingest',
  title: '读取仓库',
  description: '读取仓库资料',
  tool: 'repo_ingest',
  risk_level: 'low',
  requires_approval: false,
  expected_outputs: [],
  depends_on: [],
  user_editable: true,
  status: 'pending',
}

function renderCard(primary: { label: string; onClick?: () => void; href?: string; disabled?: boolean }) {
  return render(
    <MemoryRouter>
      <PlanCard
        summary="比较两种索引"
        steps={[step]}
        disabledStepIds={new Set()}
        editable={false}
        onToggleStep={vi.fn()}
        blocker="请先确认仓库"
        primary={primary}
        statusBadge={<span>待批准</span>}
      >
        <p>待办</p>
      </PlanCard>
    </MemoryRouter>,
  )
}

describe('PlanCard', () => {
  it('keeps the step list collapsed until the reader opens it', () => {
    renderCard({ label: '继续' })
    const details = screen.getByText('计划步骤（共 1 步，默认折叠）').closest('details')
    expect(details).not.toHaveAttribute('open')
    expect(screen.getByText('请先确认仓库')).toBeInTheDocument()
  })

  it('disables the primary button when the action is unavailable', () => {
    renderCard({ label: '确认调研仓库', disabled: true })
    expect(screen.getByRole('button', { name: '确认调研仓库' })).toBeDisabled()
  })

  it('renders the primary action as a link when it has an href', () => {
    renderCard({ label: '查看工作流', href: '/tasks/task-1/workflow' })
    expect(screen.getByRole('link', { name: '查看工作流' })).toHaveAttribute('href', '/tasks/task-1/workflow')
  })
})
