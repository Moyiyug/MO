import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { Button } from '@/components/ui/button'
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
  children,
}: PlanCardProps) {
  return (
    <section className="mo-plan-card">
      <div className="flex flex-wrap items-center gap-3">
        <h1>审阅调研计划</h1>
        {statusBadge}
      </div>
      <p className="mo-reading">{summary}</p>
      {children}
      <details>
        <summary>计划步骤（共 {steps.length} 步，默认折叠）</summary>
        <PlanStepList
          steps={steps}
          disabledStepIds={disabledStepIds}
          editable={editable}
          onToggle={onToggleStep}
        />
      </details>
      <footer className="mo-plan-primary">
        {blocker ? <p className="text-sm">{blocker}</p> : null}
        {primary?.href ? (
          <Button asChild size="lg">
            <Link to={primary.href}>{primary.label}</Link>
          </Button>
        ) : primary ? (
          <Button type="button" size="lg" onClick={primary.onClick} disabled={primary.disabled}>
            {primary.label}
          </Button>
        ) : null}
      </footer>
    </section>
  )
}
