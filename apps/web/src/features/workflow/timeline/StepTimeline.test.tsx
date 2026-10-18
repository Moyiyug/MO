import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { StepTimeline } from './StepTimeline'
import type { TimelineItem } from './timelineModel'

function item(overrides: Partial<TimelineItem> = {}): TimelineItem {
  return {
    nodeId: 'n1',
    stepId: 's1',
    index: 1,
    title: '读取仓库',
    toolLabel: '读取仓库资料',
    status: 'completed',
    summary: null,
    logs: [],
    errorMessage: null,
    nextAction: null,
    highRisk: false,
    ...overrides,
  }
}

describe('StepTimeline', () => {
  const items = [
    item({ nodeId: 'run', stepId: 'run', index: 1, title: '正在读取', status: 'running', logs: ['当前日志'] }),
    item({ nodeId: 'wait', stepId: 'wait', index: 2, title: '等待确认', status: 'waiting_user' }),
    item({ nodeId: 'old', stepId: 'old', index: 3, title: '已完成', status: 'completed', logs: ['折叠日志'] }),
  ]

  it('expands the current row, keeps other logs in details, and shows the running timer', () => {
    render(<StepTimeline items={items} currentNodeId="run" onOpenDetail={vi.fn()} />)
    expect(screen.getByText('当前日志')).toBeVisible()
    expect(screen.getByTestId('timeline-elapsed')).toBeInTheDocument()
    const details = screen.getByText('查看日志（1 行）').closest('details')
    expect(details).toHaveTextContent('折叠日志')
    expect(details).not.toHaveAttribute('open')
  })

  it('renders the approval slot on a waiting step and opens detail for that node', async () => {
    const user = userEvent.setup()
    const onOpenDetail = vi.fn()
    render(
      <StepTimeline
        items={items}
        currentNodeId="wait"
        onOpenDetail={onOpenDetail}
        renderApproval={(row) => <p>审批 {row.title}</p>}
      />,
    )
    const approval = screen.getByText('审批 等待确认')
    expect(approval).toBeInTheDocument()
    const row = approval.closest('li')
    await user.click(row!.querySelector('button')!)
    expect(onOpenDetail).toHaveBeenCalledWith('wait')
  })
})
