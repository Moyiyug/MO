import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import type { ActionDescriptor } from '@/types'

import { ReportRecoveryPanel } from './ReportRecoveryPanel'

type User = ReturnType<typeof userEvent.setup>

/** AUDIT F4: secondary recovery actions live in 更多选项 ▾; find an action wherever it is rendered. */
async function action(user: User, name: string | RegExp): Promise<HTMLElement | null> {
  const direct = screen.queryByRole('button', { name })
  if (direct) return direct
  const more = screen.queryByRole('button', { name: /更多选项/ })
  if (!more) return null
  if (more.getAttribute('aria-expanded') !== 'true') await user.click(more)
  return screen.queryByRole('menuitem', { name })
}
const RETRY = /^批准本次重试/

describe('ReportRecoveryPanel', () => {
  it('批准本次重试 calls recovery once and zero execute calls', async () => {
    const user = userEvent.setup()
    const recoveryApi = vi.fn()
    const executeApi = vi.fn()
    render(<ReportRecoveryPanel onApprove={recoveryApi} />)

    expect((await action(user, RETRY))!).toBeEnabled()
    await user.click((await action(user, RETRY))!)

    expect(recoveryApi).toHaveBeenCalledTimes(1)
    expect(executeApi).not.toHaveBeenCalled()
  })

  it('reuses one idempotency key and does not execute on a double click', async () => {
    const user = userEvent.setup()
    const recoveryApi = vi.fn()
    const executeApi = vi.fn()
    render(
      <ReportRecoveryPanel
        onApprove={recoveryApi}
        savedPhase="章节草稿"
        gapSummary="实验章缺少可引用的证据。"
        unknownCharge
        affectedSections={['实验计划']}
        idempotencyKey="recovery-same"
      />,
    )

    await user.click(screen.getByRole('checkbox', { name: '我已知晓可能产生重复费用' }))
    await user.click((await action(user, RETRY))!)
    await user.click((await action(user, RETRY))!)

    expect(recoveryApi).toHaveBeenCalledTimes(2)
    expect(recoveryApi).toHaveBeenNthCalledWith(1, 'recovery-same')
    expect(recoveryApi).toHaveBeenNthCalledWith(2, 'recovery-same')
    expect(executeApi).not.toHaveBeenCalled()
    expect(screen.getByText('已保存阶段：章节草稿')).toBeInTheDocument()
    expect(screen.getByText('实验章缺少可引用的证据。')).toBeInTheDocument()
    expect(screen.getByText(/可能的重复费用/)).toBeInTheDocument()
    expect((await action(user, '改为有限报告'))!).toBeEnabled()
    expect((await action(user, '回到研究计划'))!).toBeEnabled()
    expect((await action(user, '拒绝'))!).toBeEnabled()
  })

  it('hides retry when evidence is insufficient and shows the next action', async () => {
    const user = userEvent.setup()
    render(
      <ReportRecoveryPanel
        onApprove={vi.fn()}
        failureCode="EVIDENCE_INSUFFICIENT"
        nextAction="补研究或批准有限报告"
      />,
    )

    expect(await action(user, RETRY)).toBeNull()
    expect(screen.getByText('补研究或批准有限报告')).toBeInTheDocument()
    expect((await action(user, '改为有限报告'))!).toBeEnabled()
    expect((await action(user, '回到研究计划'))!).toBeEnabled()
  })

  it('explains the new input when the same issue repeats', async () => {
    const user = userEvent.setup()
    render(
      <ReportRecoveryPanel
        onApprove={vi.fn()}
        failureCode="OPERATOR_REVIEW"
        nextAction="需要新的输入或修复策略"
        requiredInput="需要新的研究输入或修复策略，不能只重试同一问题。"
      />,
    )

    expect(await action(user, RETRY)).toBeNull()
    expect(screen.getByText('需要新的输入或修复策略')).toBeInTheDocument()
    expect(screen.getByText('需要新的研究输入或修复策略，不能只重试同一问题。')).toBeInTheDocument()
  })

  it('uses the server action list and does not also call approve', async () => {
    const user = userEvent.setup()
    const approve = vi.fn()
    const decide = vi.fn()
    const { rerender } = render(
      <ReportRecoveryPanel
        onApprove={approve}
        onDecide={decide}
        allowedActions={['request_replan', 'reject']}
        failureCode="OPERATOR_REVIEW"
        idempotencyKey="recovery-server"
      />,
    )

    expect(await action(user, RETRY)).toBeNull()
    expect(await action(user, '改为有限报告')).toBeNull()
    await user.click((await action(user, '回到研究计划'))!)
    expect(decide).toHaveBeenCalledWith('request_replan', 'recovery-server', false)
    expect(approve).not.toHaveBeenCalled()

    rerender(
      <ReportRecoveryPanel
        onDecide={decide}
        allowedActions={['approve_retry', 'reject']}
        failureCode="OPERATOR_REVIEW"
      />,
    )
    expect((await action(user, RETRY))!).toBeInTheDocument()
    expect(await action(user, '改为有限报告')).toBeNull()

    rerender(<ReportRecoveryPanel onDecide={decide} allowedActions={[]} />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('requires a personal charge acknowledgement before paid recovery actions', async () => {
    const user = userEvent.setup()
    const decide = vi.fn()
    render(
      <ReportRecoveryPanel
        onDecide={decide}
        unknownCharge
        idempotencyKey="recovery-charge"
      />,
    )

    expect(screen.getByRole('checkbox', { name: '我已知晓可能产生重复费用' })).not.toBeChecked()
    expect((await action(user, RETRY))!).toBeDisabled()
    expect((await action(user, '改为有限报告'))!).toBeDisabled()
    expect((await action(user, '回到研究计划'))!).toBeEnabled()
    expect((await action(user, '拒绝'))!).toBeEnabled()

    await user.click(screen.getByRole('checkbox', { name: '我已知晓可能产生重复费用' }))
    expect((await action(user, RETRY))!).toBeEnabled()
    await user.click((await action(user, RETRY))!)
    expect(decide).toHaveBeenCalledWith('approve_retry', 'recovery-charge', true)
  })

  it('hides the charge checkbox when descriptors do not require charge_ack', async () => {
    const user = userEvent.setup()
    const descriptors: ActionDescriptor[] = [
      {
        action: 'approve_retry',
        decision_token: 'token-retry',
        requires: ['budget'],
        suggested_budget: { max_logical_calls: 2, max_transport_attempts: 2, max_wall_seconds: 240 },
      },
    ]
    render(
      <ReportRecoveryPanel
        onDecide={vi.fn()}
        unknownCharge
        descriptors={descriptors}
        allowedActions={['approve_retry', 'reject']}
      />,
    )

    expect(screen.queryByRole('checkbox', { name: '我已知晓可能产生重复费用' })).not.toBeInTheDocument()
    expect(screen.queryByText(/可能的重复费用/)).not.toBeInTheDocument()
    expect((await action(user, RETRY))!).toBeEnabled()
  })

  it('shows the descriptor charge message and keeps paid actions disabled until the user checks', async () => {
    const user = userEvent.setup()
    const decide = vi.fn()
    const descriptors: ActionDescriptor[] = [
      {
        action: 'approve_retry',
        decision_token: 'token-retry',
        requires: ['budget', 'charge_ack'],
        charge_ack_message: '上一次模型调用结果未知，可能已经计费；继续可能产生重复费用。',
      },
      {
        action: 'reject',
        decision_token: 'token-reject',
        requires: [],
      },
    ]
    render(
      <ReportRecoveryPanel
        onDecide={decide}
        descriptors={descriptors}
        allowedActions={['approve_retry', 'reject']}
        idempotencyKey="recovery-descriptor"
      />,
    )

    expect(screen.getByText('上一次模型调用结果未知，可能已经计费；继续可能产生重复费用。')).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: '我已知晓可能产生重复费用' })).not.toBeChecked()
    expect((await action(user, RETRY))!).toBeDisabled()
    expect((await action(user, '拒绝'))!).toBeEnabled()

    await user.click(screen.getByRole('checkbox', { name: '我已知晓可能产生重复费用' }))
    expect((await action(user, RETRY))!).toBeEnabled()
    await user.click((await action(user, RETRY))!)
    expect(decide).toHaveBeenCalledWith('approve_retry', 'recovery-descriptor', true)
  })

  it('asks for a second confirmation before starting execution', async () => {
    const user = userEvent.setup()
    const decide = vi.fn()
    render(
      <ReportRecoveryPanel
        onDecide={decide}
        allowedActions={['approve_retry', 'reject']}
        idempotencyKey="recovery-start"
      />,
    )

    await user.click((await action(user, '批准并开始'))!)
    expect(decide).not.toHaveBeenCalled()
    expect(screen.getByText('批准后会立即开始执行。请再确认一次。')).toBeInTheDocument()
    await user.click((await action(user, '确认开始执行'))!)
    expect(decide).toHaveBeenCalledWith('approve_retry', 'recovery-start', false, true)
  })

  it('keeps immediate start disabled until a required charge acknowledgement is checked', async () => {
    const user = userEvent.setup()
    render(
      <ReportRecoveryPanel
        onDecide={vi.fn()}
        unknownCharge
        allowedActions={['approve_retry']}
      />,
    )

    expect((await action(user, '批准并开始'))!).toBeDisabled()
    expect((await action(user, RETRY))!).toBeDisabled()
  })

  it('names an empty model account and does not offer a plain 批准并开始', () => {
    render(
      <ReportRecoveryPanel
        onDecide={vi.fn()}
        allowedActions={['approve_retry', 'reject']}
        failureCode="MODEL_QUOTA_EXHAUSTED"
        gapSummary="模型账户余额不足，请充值后重试。报告生成已暂停，没有产生新版本。"
      />,
    )
    expect(screen.getByRole('heading', { name: '模型账户余额不足，请充值后重试' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '已充值，重新生成' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '批准并开始' })).toBeNull()
  })
})
