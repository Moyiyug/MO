import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '@/api/client'
import type { ReportGenerationProgress } from '@/types'

import { ReportGenerationProgressCard } from './ReportGenerationProgressCard'

vi.mock('@/api/client', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/api/client')>(),
  api: vi.fn(),
}))


const runningProgress: ReportGenerationProgress = {
  task_id: 'task-1',
  status: 'running',
  phase: 'section_writing',
  phase_label: '分章节撰写',
  message: '正在处理“研究全景”章节。',
  progress_percent: 36,
  phase_index: 4,
  phase_count: 8,
  phase_completed_items: 2,
  phase_total_items: 8,
  current_section_key: 'research_landscape',
  current_section_label: '研究全景',
  started_at: '2026-08-10T11:40:00Z',
  updated_at: '2026-08-10T11:54:00Z',
  observed_at: '2026-08-10T12:00:00Z',
  elapsed_seconds: 1200,
  stage_elapsed_seconds: 360,
  estimated_remaining_seconds_low: 600,
  estimated_remaining_seconds_high: 1200,
  wait_state: 'long_running',
  can_leave_page: true,
}


describe('ReportGenerationProgressCard', () => {
  it('shows durable phase progress, elapsed time, estimate range and safe leave guidance', () => {
    render(
      <ReportGenerationProgressCard
        progress={runningProgress}
      />,
    )

    expect(screen.getByRole('heading', { name: '正在生成最终科研报告' })).toBeInTheDocument()
    expect(screen.getByText('分章节撰写')).toBeInTheDocument()
    expect(screen.getByText('已完成 2 / 8 个章节')).toBeInTheDocument()
    expect(screen.getByText('已用时 20 分钟')).toBeInTheDocument()
    expect(screen.getByText('预计剩余 10–20 分钟')).toBeInTheDocument()
    expect(screen.getByText(/本阶段响应较慢/)).toBeInTheDocument()
    expect(screen.getByText(/可以安全离开此页面/)).toBeInTheDocument()
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '36')
    expect(screen.getByText(/百分比来自已持久化阶段/)).toBeInTheDocument()
  })

  it('does not pretend work continues when generation needs review', () => {
    render(
      <ReportGenerationProgressCard
        progress={{
          ...runningProgress,
          status: 'needs_review',
          wait_state: 'needs_review',
          message: '报告生成已暂停，需要检查当前阶段后再继续。',
          can_leave_page: false,
          estimated_remaining_seconds_low: null,
          estimated_remaining_seconds_high: null,
        }}
      />,
    )

    expect(screen.getByText(/报告生成已暂停/)).toBeInTheDocument()
    expect(screen.queryByText(/可以安全离开此页面/)).not.toBeInTheDocument()
    expect(screen.queryByText(/预计剩余/)).not.toBeInTheDocument()
  })

  it('does not say execution continues while recovery approval is required', () => {
    render(
      <ReportGenerationProgressCard
        progress={{
          ...runningProgress,
          recovery: {
            interrupt_id: 'interrupt-1',
            expected_plan_version: 1,
            expected_manifest_fingerprint: 'sha256:frozen',
          },
          can_leave_page: true,
          elapsed_seconds: 720,
          wait_state: 'long_running',
        }}
      />,
    )

    expect(screen.queryByRole('heading', { name: '正在生成最终科研报告' })).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '报告生成已暂停' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '批准本次重试' })).toBeInTheDocument()
    expect(screen.queryByText(/可以安全离开此页面/)).not.toBeInTheDocument()
    expect(screen.queryByText(/任务会在后台继续/)).not.toBeInTheDocument()
    expect(screen.queryByText(/任务仍在运行/)).not.toBeInTheDocument()
  })

  it('does not show 100 percent while the candidate has a blocker', () => {
    render(
      <ReportGenerationProgressCard
        progress={{
          ...runningProgress,
          status: 'completed',
          wait_state: 'complete',
          progress_percent: 100,
          blocker_reason: 'missing_sources',
          message: '当前候选缺少来源，不能标成完成。',
          can_leave_page: false,
          estimated_remaining_seconds_low: null,
          estimated_remaining_seconds_high: null,
        }}
      />,
    )

    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '99')
    expect(screen.getByText('99%')).toBeInTheDocument()
    expect(screen.queryByText('100%')).not.toBeInTheDocument()
    expect(screen.getByText('当前候选缺少来源，不能标成完成。')).toBeInTheDocument()
  })

  it('shows the typed next action and hides retry for an evidence failure', () => {
    render(
      <ReportGenerationProgressCard
        progress={{
          ...runningProgress,
          recovery: {
            interrupt_id: 'interrupt-1',
            expected_plan_version: 1,
            expected_manifest_fingerprint: 'sha256:frozen',
            failure_code: 'EVIDENCE_INSUFFICIENT',
          },
          next_action: '补研究或批准有限报告',
          required_input: '需要新的研究输入或修复策略，不能只重试同一问题。',
          can_leave_page: false,
        }}
      />,
    )

    expect(screen.queryByRole('button', { name: '批准本次重试' })).not.toBeInTheDocument()
    expect(screen.getByText('补研究或批准有限报告')).toBeInTheDocument()
    expect(screen.getByText('需要新的研究输入或修复策略，不能只重试同一问题。')).toBeInTheDocument()
    expect(screen.queryByText(/可以安全离开此页面/)).not.toBeInTheDocument()
  })

  it('shows ingest, literature, and comparison status from the progress payload', () => {
    render(
      <ReportGenerationProgressCard
        progress={{
          ...runningProgress,
          ingest_note: '早期摄取子阶段没有单独完成记录，已被后续索引导出覆盖。',
          literature_note: '调研调用已完成，但没有抓到可引用页面。',
          comparison_note: '批准的仓库还没有全部摄取完成，比较先停下来。',
        }}
      />,
    )

    expect(screen.getByRole('list', { name: '摄取与资料状态' })).toBeInTheDocument()
    expect(screen.getByText('早期摄取子阶段没有单独完成记录，已被后续索引导出覆盖。')).toBeInTheDocument()
    expect(screen.getByText('调研调用已完成，但没有抓到可引用页面。')).toBeInTheDocument()
    expect(screen.getByText('批准的仓库还没有全部摄取完成，比较先停下来。')).toBeInTheDocument()
  })

  describe('bounded report acknowledgement', () => {
    beforeEach(() => {
      vi.mocked(api).mockReset()
    })

    async function chooseBounded(
      requiresUnknownChargeAck: boolean | undefined,
    ): Promise<void> {
      const user = userEvent.setup()
      render(
        <ReportGenerationProgressCard
          progress={{
            ...runningProgress,
            recovery: {
              interrupt_id: 'interrupt-1',
              expected_plan_version: 1,
              expected_manifest_fingerprint: 'sha256:frozen',
              failure_code: 'EVIDENCE_INSUFFICIENT',
              allowed_actions: ['choose_bounded_report', 'request_replan', 'reject'],
              ...(requiresUnknownChargeAck === undefined
                ? {}
                : { requires_unknown_charge_ack: requiresUnknownChargeAck }),
            },
          }}
        />,
      )
      if (requiresUnknownChargeAck) {
        await user.click(screen.getByRole('checkbox', { name: '我已知晓可能产生重复费用' }))
      }
      await user.click(screen.getByRole('button', { name: '改为有限报告' }))
    }

    it('sends the acknowledgement when the backend requires it', async () => {
      await chooseBounded(true)
      expect(api).toHaveBeenCalledTimes(1)
      const [path, init] = vi.mocked(api).mock.calls[0]
      expect(path).toBe('/api/tasks/task-1/report/recovery')
      expect(JSON.parse(String(init?.body))).toEqual({
        interrupt_id: 'interrupt-1',
        idempotency_key: 'recovery-interrupt-1',
        expected_plan_version: 1,
        expected_manifest_fingerprint: 'sha256:frozen',
        action: 'choose_bounded_report',
        acknowledge_possible_duplicate_charge: true,
        approved_budget: {
          max_logical_calls: 24,
          max_transport_attempts: 48,
          max_wall_seconds: 1200,
        },
      })
    })

    it('keeps an unknown recovery decision locked and only re-reads when asked', async () => {
      vi.mocked(api).mockRejectedValueOnce(new TypeError('private transport detail'))
      const refresh = vi.fn().mockResolvedValue(undefined)
      render(<ReportGenerationProgressCard
        onRefresh={refresh}
        progress={{ ...runningProgress, recovery: {
          interrupt_id: 'interrupt-unknown',
          expected_plan_version: 1,
          expected_manifest_fingerprint: 'sha256:frozen',
          allowed_actions: ['choose_bounded_report', 'reject'],
        } }}
      />)
      const action = screen.getByRole('button', { name: '改为有限报告' })
      await userEvent.click(action)
      expect(await screen.findByText('结果待核对')).toBeInTheDocument()
      expect(action).toBeDisabled()
      await userEvent.click(screen.getByRole('button', { name: '核对报告恢复状态' }))
      expect(refresh).toHaveBeenCalledTimes(1)
      expect(api).toHaveBeenCalledTimes(1)
      expect(screen.queryByText('private transport detail')).not.toBeInTheDocument()
    })

    it('posts charge_ack false when a descriptor does not require it', async () => {
      const user = userEvent.setup()
      render(
        <ReportGenerationProgressCard
          progress={{
            ...runningProgress,
            recovery: {
              interrupt_id: 'interrupt-1',
              expected_plan_version: 1,
              expected_manifest_fingerprint: 'sha256:frozen',
              failure_code: 'EVIDENCE_INSUFFICIENT',
              allowed_actions: ['choose_bounded_report', 'reject'],
              available_actions: [
                {
                  action: 'choose_bounded_report',
                  decision_token: 'token-bounded',
                  requires: ['budget'],
                  suggested_budget: {
                    max_logical_calls: 24,
                    max_transport_attempts: 48,
                    max_wall_seconds: 1200,
                  },
                },
              ],
            },
          }}
        />,
      )

      await user.click(screen.getByRole('button', { name: '改为有限报告' }))
      const [path, init] = vi.mocked(api).mock.calls[0]
      expect(path).toBe('/api/tasks/task-1/decisions')
      expect(JSON.parse(String(init?.body))).toMatchObject({
        decision_token: 'token-bounded',
        action: 'choose_bounded_report',
        charge_ack: false,
        start_execution: false,
      })
    })

    it('does not acknowledge a bounded report when the backend does not require it', async () => {
      await chooseBounded(false)
      const init = vi.mocked(api).mock.calls[0][1]
      expect(JSON.parse(String(init?.body)).acknowledge_possible_duplicate_charge).toBe(false)
      expect(screen.queryByText(/可能的重复费用/)).not.toBeInTheDocument()
    })
  })
})
