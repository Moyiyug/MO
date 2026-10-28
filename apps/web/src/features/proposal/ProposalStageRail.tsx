import { Check, Circle, CircleDot, History, Rocket, Telescope } from 'lucide-react'

import type { ProposalStage, ProposalView } from '@/types/proposal'

const STAGE_HINT: Record<ProposalStage, string> = {
  intake: '动机、约束、已有材料',
  landscape: '领域全景与方法族',
  converge: '收敛成一个研究问题',
  vet: '方向质询与选择',
  contract: '研究契约与任务',
}

export interface ProposalStageRailProps {
  view: ProposalView
  viewing: ProposalStage
  onView: (stage: ProposalStage) => void
  onUpgrade: () => void
  busy?: boolean
}

export function ProposalStageRail({ view, viewing, onView, onUpgrade, busy }: ProposalStageRailProps) {
  const { limits } = view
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
                <button type="button" className={`mo-pr-step is-stage-${s.id} is-${s.state} ${viewing === s.id ? 'is-viewing' : ''}`}
                  aria-current={s.state === 'active' ? 'step' : undefined} onClick={() => onView(s.id)}>
                  <span className="mo-pr-step-dot" aria-hidden="true"><Icon /></span>
                  <span className="mo-pr-step-text">
                    <strong>{i + 1}. {s.label}</strong>
                    <small>{s.state === 'stale' ? '前面改过，可能需要更新' : STAGE_HINT[s.id]}</small>
                  </span>
                  {s.rounds ? <span className="mo-pr-step-count" title="已问轮数">{s.rounds}</span> : null}
                </button>
              </li>
            )
          })}
        </ol>
        <section className="mo-pr-depth" aria-label="深度档位">
          <h3>深度档位</h3>
          <p><strong>{view.depth === 'deep' ? '深入' : '快速'}</strong>：每阶段最多 {limits.stage_rounds} 轮、全程 {limits.total_rounds} 轮，每轮 ≤{limits.per_round} 题；已用 {view.round_count} 轮。</p>
          {view.depth === 'fast' ? (
            <button type="button" className="ui-btn ui-btn--secondary" disabled={busy} onClick={onUpgrade}>
              <Rocket aria-hidden="true" />升级为深入
            </button>
          ) : null}
        </section>
      </div>
    </aside>
  )
}
