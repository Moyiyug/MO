import { Check, Circle, CircleDot, History, Rocket, Telescope } from 'lucide-react'
import { useRef, useState, type ReactNode } from 'react'

import { useProposalAction, useProposalActionPending, useReadCurrentProposal } from '@/api/proposals'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { notebookWriteUnconfirmed } from '@/features/notebook/notebookWrites'
import type { ProposalStage, ProposalView } from '@/types/proposal'

const STAGE_HINT: Record<ProposalStage, string> = {
  intake: '动机、约束、已有材料',
  landscape: '领域全景与方法族',
  converge: '收敛成一个研究问题',
  vet: '方向质询与选择',
  contract: '研究契约与任务',
}
const STATE_TEXT = { done: '已完成', active: '当前阶段', todo: '未开始', stale: '待更新' }

export interface ProposalStageRailProps {
  view: ProposalView
  viewing: ProposalStage
  onView: (stage: ProposalStage) => void
  busy?: boolean
  children?: ReactNode
}

export function ProposalStageRail({ view, viewing, onView, busy, children }: ProposalStageRailProps) {
  const { limits } = view
  const action = useProposalAction(view.conversation_id)
  const actionPending = useProposalActionPending(view.conversation_id)
  const readCurrent = useReadCurrentProposal(view.conversation_id)
  const [feedback, setFeedback] = useState<'unknown' | 'failed' | 'checking' | 'read-failed' | 'read' | null>(null)
  const upgrading = useRef(false)
  async function upgrade() {
    if (busy || actionPending || upgrading.current) return
    upgrading.current = true
    setFeedback(null)
    try {
      const latest = await action.mutateAsync({ type: 'depth', depth: 'deep' })
      if (latest?.depth !== 'deep') setFeedback('unknown')
    } catch (error) {
      setFeedback(notebookWriteUnconfirmed(error) ? 'unknown' : 'failed')
    } finally {
      upgrading.current = false
    }
  }
  async function check() {
    setFeedback('checking')
    try {
      const latest = await readCurrent()
      setFeedback(latest.depth === 'deep' ? null : 'read')
    } catch {
      setFeedback('read-failed')
    }
  }
  return (
    <aside className="mo-nb-col mo-pr-rail" aria-label="开题阶段">
      <header className="mo-nb-col-head"><h2>开题进度</h2></header>
      <div className="mo-nb-col-body">
        {view.seed ? <p className="mo-pr-seed"><Telescope aria-hidden="true" />{view.seed}</p> : null}
        <ol className="mo-pr-steps">
          {view.stages.map((s, i) => {
            const Icon = s.state === 'done' ? Check : s.state === 'active' ? CircleDot : s.state === 'stale' ? History : Circle
            return (
              <li key={s.id}>
                <button type="button" className={`mo-pr-step is-${s.state} ${viewing === s.id ? 'is-viewing' : ''}`}
                  aria-current={s.id === view.stage ? 'step' : undefined} aria-pressed={viewing === s.id} onClick={() => onView(s.id)}>
                  <span className="mo-pr-step-dot" aria-hidden="true"><Icon /></span>
                  <span className="mo-pr-step-text">
                    <strong>{i + 1}. {s.label}</strong>
                    <small>{s.id === view.stage ? STATE_TEXT.active : STATE_TEXT[s.state]} · {STAGE_HINT[s.id]}</small>
                  </span>
                  {s.rounds ? <span className="mo-pr-step-count" title="已问轮数">{s.rounds}</span> : null}
                </button>
              </li>
            )
          })}
        </ol>
        {children}
        <details className="mo-pr-depth">
          <summary>开题深度 · {view.depth === 'deep' ? '深入' : '快速'}</summary>
          <p><strong>{view.depth === 'deep' ? '深入' : '快速'}</strong>：每阶段最多 {limits.stage_rounds} 轮、全程 {limits.total_rounds} 轮，每轮 ≤{limits.per_round} 题；已用 {view.round_count} 轮。</p>
          {feedback === 'failed' ? <ActionFeedback state="submit-error" description="未能升级开题深度，请重试。" /> : null}
          {feedback === 'checking' ? <ActionFeedback state="loading" title="正在读取开题深度" /> : null}
          {feedback === 'read' ? <ActionFeedback state="unknown" description="服务端仍显示快速模式。可以重新提交升级。" /> : null}
          {feedback === 'unknown' || feedback === 'read-failed' ? <ActionFeedback state="unknown"
            description={feedback === 'read-failed' ? '开题进度读取失败。' : '暂时无法确认开题深度是否更新。'}
            action={<button type="button" className="m3-btn m3-btn--outlined" onClick={() => void check()}>核对开题深度</button>} /> : null}
          {view.depth === 'fast' ? (
            <button type="button" className="m3-btn m3-btn--outlined" disabled={busy || actionPending || feedback === 'unknown' || feedback === 'checking' || feedback === 'read-failed'} onClick={() => void upgrade()}>
              <Rocket aria-hidden="true" />升级为深入
            </button>
          ) : null}
        </details>
      </div>
    </aside>
  )
}
