import { AlertTriangle } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { RISK_LEVEL_COPY, STEP_TOOL_COPY } from '@/lib/uiCopy'
import { cn } from '@/lib/utils'
import type { PlanStep } from '@/types'

interface PlanStepListProps {
  steps: PlanStep[]
  disabledStepIds: Set<string>
  editable: boolean
  onToggle: (stepId: string) => void
}

export function PlanStepList({ steps, disabledStepIds, editable, onToggle }: PlanStepListProps) {
  return (
    <section aria-labelledby="plan-steps-title">
      <div>
        <h2 id="plan-steps-title" className="text-base font-semibold">计划步骤</h2>
        <p className="text-sm text-[var(--mo-ink-muted)]">高风险步骤在执行时仍会单独审批。</p>
      </div>
      <ol className="mt-3 space-y-2">
        {steps.map((step, index) => {
          const enabled = !disabledStepIds.has(step.id)
          const highRisk = step.risk_level === 'high' || step.requires_approval
          return (
            <li
              key={step.id}
              className={cn(
                'grid gap-3 border border-[var(--mo-line)] bg-background/70 p-4 sm:grid-cols-[2rem_minmax(0,1fr)_auto]',
                !enabled && 'opacity-55',
                highRisk && 'border-amber-400',
              )}
            >
              <span className="font-mono text-xs text-blue-700">{String(index + 1).padStart(2, '0')}</span>
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <h3 className="break-words font-medium">{step.title}</h3>
                  {highRisk && <AlertTriangle className="h-4 w-4 text-amber-700" aria-label="需审批" />}
                </div>
                <p className="mt-1 break-words text-sm text-[var(--mo-ink-muted)]">{step.description}</p>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  <Badge variant="outline">{STEP_TOOL_COPY[step.tool]?.label ?? step.tool}</Badge>
                  <Badge variant="outline">{RISK_LEVEL_COPY[step.risk_level]?.label ?? step.risk_level}</Badge>
                </div>
              </div>
              {editable && step.user_editable && (
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={enabled} onChange={() => onToggle(step.id)} />
                  启用
                </label>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
