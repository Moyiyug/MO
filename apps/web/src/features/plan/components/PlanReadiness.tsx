import { CheckCircle2, CircleAlert } from 'lucide-react'

import { MetricChip } from '@/components/common/visual'
import type { PlanReadinessInput } from '../planReadiness'

interface PlanReadinessProps extends PlanReadinessInput {
  highRiskStepCount: number
}

export function PlanReadiness({
  persistedRepoCount,
  missingRequiredClarifications,
  rubricValid,
  highRiskStepCount,
}: PlanReadinessProps) {
  const checks = [
    {
      label: '调研仓库',
      ok: persistedRepoCount > 0,
      detail:
        persistedRepoCount > 0
          ? `已写回 ${persistedRepoCount} 个仓库。`
          : '至少确认一个仓库后才能批准。',
    },
    {
      label: '必答澄清',
      ok: missingRequiredClarifications === 0,
      detail:
        missingRequiredClarifications === 0
          ? '必答项已完成。'
          : `仍有 ${missingRequiredClarifications} 个必答问题。`,
    },
    {
      label: '评分权重',
      ok: rubricValid,
      detail: rubricValid ? '权重总和为 1.00。' : '调整权重总和至 1.00。',
    },
    {
      label: '执行审批',
      ok: true,
      warning: highRiskStepCount > 0,
      detail:
        highRiskStepCount > 0
          ? `${highRiskStepCount} 个步骤仍会在执行前单独审批。`
          : '没有额外高风险步骤。',
    },
  ]

  return (
    <section className="border-t border-[var(--mo-line)] pt-4" aria-labelledby="plan-readiness-title">
      <h2 id="plan-readiness-title" className="text-sm font-semibold">批准检查</h2>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        {checks.map((check) => (
          <div key={check.label} className="border border-[var(--mo-line)] bg-background/70 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-sm font-medium">{check.label}</span>
              <MetricChip
                label={check.warning ? '执行时审批' : check.ok ? '通过' : '未完成'}
                tone={check.warning ? 'amber' : check.ok ? 'green' : 'red'}
                icon={
                  check.ok && !check.warning ? (
                    <CheckCircle2 className="h-4 w-4" aria-hidden />
                  ) : (
                    <CircleAlert className="h-4 w-4" aria-hidden />
                  )
                }
              />
            </div>
            <p className="mt-2 text-xs text-[var(--mo-ink-muted)]">{check.detail}</p>
          </div>
        ))}
      </div>
    </section>
  )
}
