import { AlertTriangle, Check } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import type { PlanStep } from '@/types'

import { PlanStepList } from './PlanStepList'

interface PlanCardProps {
  summary: string
  steps: PlanStep[]
  disabledStepIds: Set<string>
  editable: boolean
  onToggleStep: (stepId: string) => void
  blocker: string | null
  primary?: { label: string; onClick?: () => void; href?: string; disabled?: boolean }
  statusBadge: ReactNode
  /** B-task-plan side sheet: readiness checklist mirrored from the todo rows. */
  checklist?: Array<{ id: string; label: string; done: boolean }>
  /** Extra content under the primary action (regenerate / replan / background). */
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
  statusBadge,
  checklist,
  sideFooter,
  children,
}: PlanCardProps) {
  return (
    <div className="m3-grid-2 m3-plan">
      <section className="m3-panel mo-plan-card m3-plan-main">
        <div className="m3-plan-head">
          <h1 className="m3-section-title">审阅调研计划</h1>
          {statusBadge}
        </div>
        <p className="m3-plan-summary">{summary}</p>
        <div className="m3-plan-todos">{children}</div>
        <details className="m3-plan-steps">
          <summary>计划步骤（共 {steps.length} 步，默认折叠）</summary>
          <PlanStepList
            steps={steps}
            disabledStepIds={disabledStepIds}
            editable={editable}
            onToggle={onToggleStep}
          />
        </details>
      </section>
      <aside className="m3-panel m3-plan-side m3-sticky-side" aria-label="准备开始">
        <h2 className="m3-side-title">准备开始</h2>
        {checklist?.length ? (
          <ul className="m3-checklist">
            {checklist.map((item) => (
              <li key={item.id} data-done={item.done || undefined}>
                {item.done ? <Check aria-hidden strokeWidth={2.6} /> : <AlertTriangle aria-hidden />}
                {item.label}
              </li>
            ))}
          </ul>
        ) : null}
        <footer className="mo-plan-primary m3-plan-primary">
          {blocker ? <p className="m3-plan-blocker">{blocker}</p> : null}
          {primary?.href ? (
            <Link to={primary.href} className="m3-btn m3-btn--filled m3-btn--block">{primary.label}</Link>
          ) : primary ? (
            <button type="button" className="m3-btn m3-btn--filled m3-btn--block" onClick={primary.onClick} disabled={primary.disabled}>
              {primary.label}
            </button>
          ) : null}
        </footer>
        {sideFooter}
      </aside>
    </div>
  )
}
