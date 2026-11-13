import { ArrowRight, ClipboardCheck } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import type { PlanStep } from '@/types'

import { PlanStepList } from './PlanStepList'

interface PlanCardProps {
  summary: string | null
  steps: PlanStep[]
  disabledStepIds: Set<string>
  editable: boolean
  onToggleStep: (stepId: string) => void
  blocker: string | null
  primary?: { label: string; onClick?: () => void; href?: string; disabled?: boolean }
  current?: ReactNode
  sideFooter?: ReactNode
  children: ReactNode
}

export function PlanCard({
  summary,
  steps,
  disabledStepIds,
  editable,
  onToggleStep,
  blocker,
  primary,
  current,
  sideFooter,
  children,
}: PlanCardProps) {
  return (
    <div className="m3-fixed-task-content m3-fixed-task-plan">
      {current || primary || blocker ? (
        <section className="m3-task-current" aria-labelledby="plan-current-title">
          <div className="m3-task-current-heading">
            <ClipboardCheck aria-hidden="true" />
            <h2 id="plan-current-title">当前操作</h2>
          </div>
          {current}
          <footer className="m3-task-current-actions">
            {blocker ? <p>{blocker}</p> : null}
            {primary?.href ? (
              <Link to={primary.href} className="m3-btn m3-btn--filled">{primary.label}<ArrowRight aria-hidden="true" /></Link>
            ) : primary ? (
              <button type="button" className="m3-btn m3-btn--filled" onClick={primary.onClick} disabled={primary.disabled}>
                {primary.label}
              </button>
            ) : null}
          </footer>
        </section>
      ) : null}
      <div className="m3-fixed-task-plan-grid">
        <section className="m3-panel mo-plan-card m3-plan-main">
          <h2 className="m3-section-title">{summary ? '计划摘要' : '调研计划'}</h2>
          {summary && <p className="m3-plan-summary">{summary}</p>}
          <details className="m3-plan-steps">
            <summary>计划步骤（共 {steps.length} 步）</summary>
            <PlanStepList
              steps={steps}
              disabledStepIds={disabledStepIds}
              editable={editable}
              onToggle={onToggleStep}
            />
          </details>
          <div className="m3-plan-todos">{children}</div>
        </section>
        {sideFooter && <aside className="m3-panel m3-plan-side" aria-label="计划背景和管理">{sideFooter}</aside>}
      </div>
    </div>
  )
}
