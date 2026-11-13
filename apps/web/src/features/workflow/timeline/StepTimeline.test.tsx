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
  it('explains terminal unknown state once above the list while retaining each badge and distinct evidence', () => {
    render(<StepTimeline items={[
      item({ nodeId: 'a', stepId: 'a', status: 'pending', statusUnconfirmed: true, summary: '已读取目录', logs: ['本次日志'] }),
      item({ nodeId: 'b', stepId: 'b', status: 'pending', statusUnconfirmed: true, summary: '正在核对依赖' }),
    ]} currentNodeId={null} onOpenDetail={vi.fn()} />)
    const explanation = screen.getByText('执行已结束，标为“状态未确认”的步骤尚未收到最终状态。')
    expect(explanation.closest('li')).toBeNull()
    expect(screen.getAllByText('状态未确认')).toHaveLength(2)
    expect(screen.queryByText('执行已结束，未收到此步骤的最终状态。')).not.toBeInTheDocument()
    expect(screen.getByText('已读取目录')).toBeVisible()
    expect(screen.getByText('正在核对依赖')).toBeVisible()
    expect(screen.getByText('本次日志').closest('details')).not.toHaveAttribute('open')
  })

  it('explains approval actions in ordinary text while retaining technical logs', () => {
    render(<StepTimeline items={[item({ status: 'waiting_user', nextAction: 'approve_step', logs: ['next_action=approve_step'] })]} currentNodeId="n1" onOpenDetail={vi.fn()} />)
    expect(screen.getByText('请审阅上方的授权对象，再决定是否继续。')).toBeVisible()
    expect(screen.queryByText('approve_step')).not.toBeInTheDocument()
    expect(screen.getByText('next_action=approve_step').closest('details')).not.toHaveAttribute('open')
  })

  it('keeps specific next steps and omits unrecognized internal action codes', () => {
    const view = render(<StepTimeline items={[item({ nextAction: '请补充评估标准后重新规划。' })]} currentNodeId="n1" onOpenDetail={vi.fn()} />)
    expect(screen.getByText('请补充评估标准后重新规划。')).toBeVisible()
    view.rerender(<StepTimeline items={[item({ nextAction: 'retry_internal_step' })]} currentNodeId="n1" onOpenDetail={vi.fn()} />)
    expect(screen.queryByText('retry_internal_step')).not.toBeInTheDocument()
  })

  const items = [
    item({ nodeId: 'run', stepId: 'run', index: 1, title: '正在读取', status: 'running', logs: ['当前日志'] }),
    item({ nodeId: 'wait', stepId: 'wait', index: 2, title: '等待确认', status: 'waiting_user' }),
    item({ nodeId: 'old', stepId: 'old', index: 3, title: '已完成', status: 'completed', logs: ['折叠日志'] }),
  ]

  it('keeps logs in disclosures, including the current row, and shows the running timer', () => {
    render(<StepTimeline items={items} currentNodeId="run" onOpenDetail={vi.fn()} />)
    expect(screen.getByText('当前日志').closest('details')).not.toHaveAttribute('open')
    expect(screen.getByTestId('timeline-elapsed')).toBeInTheDocument()
    const details = screen.getByText('折叠日志').closest('details')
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
