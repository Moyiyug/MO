import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ReportRegenerationPreview } from './RegenerationPlanPreview'
import { readerContractSupported, recoveryContextFromProgress, regenerationNextStep } from '../readerContract'

describe('ReportRegenerationPreview', () => {
  it('approves without executing and sends the server plan id only from execute', async () => {
    const user = userEvent.setup()
    const approve = vi.fn()
    const execute = vi.fn()
    const plan = {
      id: 'plan-1',
      fingerprint: 'sha256:abc',
      rewrite_sections: ['conclusion'],
      revalidate_sections: ['decision_path'],
      reuse_sections: ['experiment_plan'],
      status: 'proposed' as const,
    }
    const view = render(
      <ReportRegenerationPreview plan={plan} onApprove={approve} onExecute={execute} scopeError="RESEARCH_REPLAN_REQUIRED" />,
    )

    expect(screen.getByText('重写：conclusion')).toBeInTheDocument()
    expect(screen.getByText('仅重检：decision_path')).toBeInTheDocument()
    expect(screen.getByText('复用：experiment_plan')).toBeInTheDocument()
    expect(screen.getByText(regenerationNextStep('RESEARCH_REPLAN_REQUIRED'))).toBeInTheDocument()
    expect(regenerationNextStep('FULL_REGENERATION_REQUIRED')).toContain('全量报告重建')
    await user.click(screen.getByRole('button', { name: '批准再生成计划' }))
    expect(approve).toHaveBeenCalledTimes(1)
    expect(execute).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: '执行再生成' })).toBeDisabled()

    view.rerender(
      <ReportRegenerationPreview plan={{ ...plan, status: 'approved' }} onApprove={approve} onExecute={execute} />,
    )
    await user.click(screen.getByRole('button', { name: '执行再生成' }))
    expect(execute).toHaveBeenCalledWith('plan-1', 'sha256:abc')
  })
})

describe('reader contract recovery context', () => {
  it('rejects an unknown contract and restores recovery only from the server payload', () => {
    expect(readerContractSupported('reader-support-v2')).toBe(true)
    expect(readerContractSupported(null)).toBe(true)
    expect(readerContractSupported('reader-support-v9')).toBe(false)
    const recovery = { interrupt_id: 'int-1' }
    expect(recoveryContextFromProgress({ recovery })).toBe(recovery)
    expect(recoveryContextFromProgress({})).toBeUndefined()
  })
})