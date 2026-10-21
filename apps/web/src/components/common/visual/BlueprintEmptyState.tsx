import type { ReactNode } from 'react'
import { Archive } from 'lucide-react'

interface BlueprintEmptyStateProps {
  title: string
  description?: string
  icon?: ReactNode
  action?: ReactNode
}

/** M3 empty / error state card (name kept for existing call sites). */
export function BlueprintEmptyState({
  title,
  description,
  icon,
  action,
}: BlueprintEmptyStateProps) {
  return (
    <div className="m3-empty">
      <span className="m3-empty-icon" aria-hidden>
        {icon ?? <Archive />}
      </span>
      <p className="m3-empty-title">{title}</p>
      {description && <p className="m3-empty-desc">{description}</p>}
      {action && <div className="m3-empty-action">{action}</div>}
    </div>
  )
}
