import { useState } from 'react'

import { MOError } from '@/api/client'
import { type KernelApprovalOutcome, useAnswerKernelApproval, type useKernelApprovals } from '@/api/kernel'
import { useApprovalDecisionUi } from '@/stores/approvalDecisionUiStore'

type ApprovalQuery = ReturnType<typeof useKernelApprovals>

export function useKernelApprovalDecision(
  approvals: ApprovalQuery,
  ownsSession: (sessionId: string | undefined) => boolean,
) {
  const answer = useAnswerKernelApproval()
  const { issues, checking, submitting } = useApprovalDecisionUi()
  const [checked, setChecked] = useState('')

  async function submit(id: string, outcome: KernelApprovalOutcome) {
    const current = useApprovalDecisionUi.getState()
    if (current.submitting || current.checking || approvals.error || current.issues.has(id)) return
    const sessionId = approvals.data?.find((approval) => approval.id === id)?.session_id
    useApprovalDecisionUi.setState({ submitting: true })
    setChecked('')
    try {
      await answer.mutateAsync({ id, outcome })
    } catch (error) {
      const status = error instanceof MOError ? error.status : 0
      const retired = status === 404 || status === 409
      const text = status === 404 ? '此许可已过期或已处理。'
        : status === 409 ? '此许可已处理或状态已变化。'
        : !status || status === 504 ? '结果待核对，暂时无法确认许可决定是否已提交。'
        : '许可决定提交失败。'
      useApprovalDecisionUi.setState((state) => ({
        issues: new Map(state.issues).set(id, { text, retired, sessionId }),
      }))
    } finally {
      useApprovalDecisionUi.setState({ submitting: false })
    }
  }

  async function check() {
    const current = useApprovalDecisionUi.getState()
    if (current.checking || current.submitting) return
    useApprovalDecisionUi.setState({ checking: true })
    setChecked('')
    try {
      const result = await approvals.refetch({ throwOnError: true })
      if (!result.data) throw new Error('Approval list unavailable')
      const pending = new Set(result.data.map(({ id }) => id))
      const next = new Map(current.issues)
      const messages = new Set<string>()
      for (const [id, issue] of current.issues) {
        if (!ownsSession(issue.sessionId) || !issue.text) continue
        if (!pending.has(id)) {
          next.set(id, { ...issue, text: '', retired: true })
          messages.add('此许可已不在待处理列表中。')
        } else if (issue.retired) {
          messages.add('服务仍列出该许可，但原决定已失效，请等待状态更新。')
        } else {
          next.delete(id)
          messages.add('服务仍在等待决定。可以重新选择。')
        }
      }
      useApprovalDecisionUi.setState({ issues: next })
      setChecked([...messages].join(' '))
    } catch {
      setChecked('许可读取失败，状态暂未同步。')
    } finally {
      useApprovalDecisionUi.setState({ checking: false })
    }
  }

  const visibleIssues = [...issues].filter(([, issue]) => issue.text && ownsSession(issue.sessionId))
  const hasIssues = visibleIssues.length > 0
  const feedback = (
    <>
      {visibleIssues.map(([id, issue]) => <p key={id} role="alert" className="text-sm text-m3-error">{issue.text}</p>)}
      {approvals.error && !hasIssues ? (
        <p role="alert" className="text-sm text-m3-error">
          {approvals.data ? '许可读取失败，保留上次列表。状态暂未同步。' : '许可读取失败，暂时无法取得待处理许可。'}
        </p>
      ) : null}
      {checked ? <p role="status" className="text-sm text-m3-on-surface-variant">{checked}</p> : null}
      {hasIssues || approvals.error ? (
        <button type="button" className="m3-btn m3-btn--outlined" disabled={checking || submitting}
          onClick={() => void check()}>{checking ? '正在核对…' : hasIssues ? '核对许可状态' : '重新读取许可'}</button>
      ) : null}
    </>
  )

  return {
    submit, feedback,
    hasFeedback: Boolean(hasIssues || approvals.error || checked),
    hasDecisionFeedback: Boolean(hasIssues || checked),
    isBusy: (id: string) => submitting || checking || Boolean(approvals.error) ||
      issues.has(id),
  }
}
