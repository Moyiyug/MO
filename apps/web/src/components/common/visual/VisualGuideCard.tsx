import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'
import { OrnamentLayer } from './OrnamentLayer'
import type { OrnamentVariant } from './ornamentTypes'

interface VisualGuideCardProps {
  eyebrow?: string
  title: string
  description?: string
  action?: ReactNode
  steps?: string[]
  ornament?: OrnamentVariant
  className?: string
}

export function VisualGuideCard({
  eyebrow,
  title,
  description,
  action,
  steps,
  ornament = 'route',
  className,
}: VisualGuideCardProps) {
  return (
    <aside
      className={cn(
        'mo-ornament-host m3-sheet-card m3-sheet-card--tinted',
        className,
      )}
    >
      <OrnamentLayer
        variant={ornament}
        placement="top-right"
        density="low"
      />
      <div className="mo-ornament-content space-y-3">
        {eyebrow && (
          <p className="text-xs font-semibold text-muted-foreground">
            {eyebrow}
          </p>
        )}
        <div className="space-y-1">
          <h3 className="text-sm font-semibold text-foreground">{title}</h3>
          {description && (
            <p className="text-sm leading-6 text-muted-foreground">
              {description}
            </p>
          )}
        </div>
        {steps && steps.length > 0 && (
          <ol className="space-y-2 text-xs text-muted-foreground">
            {steps.map((step, index) => (
              <li key={step} className="flex gap-2">
                <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-m3-surface-container-high text-xs font-medium text-m3-on-surface-variant">
                  {index + 1}
                </span>
                <span className="min-w-0 break-words">{step}</span>
              </li>
            ))}
          </ol>
        )}
        {action && <div className="pt-1">{action}</div>}
      </div>
    </aside>
  )
}
