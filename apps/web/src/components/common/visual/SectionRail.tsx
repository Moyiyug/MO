import type { ReactNode } from 'react'
import { CheckCircle2, Circle, CircleAlert, CircleDot, XCircle } from 'lucide-react'

import { cn } from '@/lib/utils'
import type { NodeStatus } from '@/types/enums'

type RailStatus = NodeStatus | 'active'

export interface SectionRailItem {
  id: string
  label: string
  description?: ReactNode
  status?: RailStatus
  onClick?: () => void
}

interface SectionRailProps {
  items: SectionRailItem[]
  className?: string
}

const STATUS_CLASS: Record<RailStatus, string> = {
  active: 'border-m3-info-line bg-m3-primary-selected text-m3-on-primary-container',
  pending: 'border-m3-outline-variant bg-m3-surface-container-low text-m3-on-surface-variant',
  running: 'border-m3-info-line bg-m3-primary-selected text-m3-on-primary-container mo-node-running',
  waiting_user: 'border-m3-warn-line bg-m3-warn-surface text-m3-on-warn mo-node-waiting',
  completed: 'border-m3-ok-line bg-m3-ok-surface text-m3-on-ok',
  failed: 'border-m3-error-line bg-m3-error-surface text-m3-on-error-container',
  skipped: 'border-m3-outline-variant bg-m3-surface-container-high text-m3-muted',
}

function RailIcon({ status }: { status: RailStatus }) {
  if (status === 'completed') return <CheckCircle2 className="h-3.5 w-3.5" aria-hidden />
  if (status === 'failed') return <XCircle className="h-3.5 w-3.5" aria-hidden />
  if (status === 'waiting_user') return <CircleAlert className="h-3.5 w-3.5" aria-hidden />
  if (status === 'running' || status === 'active') {
    return <CircleDot className="h-3.5 w-3.5" aria-hidden />
  }
  return <Circle className="h-3.5 w-3.5" aria-hidden />
}

export function SectionRail({ items, className }: SectionRailProps) {
  return (
    <ol className={cn('space-y-0', className)}>
      {items.map((item, index) => {
        const status = item.status ?? 'pending'
        const content = (
          <>
            <span
              className={cn(
                'relative z-10 mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs shadow-sm',
                STATUS_CLASS[status],
              )}
            >
              <RailIcon status={status} />
            </span>
            <span className="min-w-0 flex-1 pb-4">
              <span className="block truncate text-sm font-medium">{item.label}</span>
              {item.description && (
                <span className="mt-0.5 block break-words text-xs leading-5 text-muted-foreground">
                  {item.description}
                </span>
              )}
            </span>
          </>
        )

        return (
          <li key={item.id} className="relative flex gap-3">
            {index < items.length - 1 && (
              <span
                className="absolute left-[13px] top-7 h-[calc(100%-1.75rem)] w-px bg-[var(--mo-line)]"
                aria-hidden
              />
            )}
            {item.onClick ? (
              <button
                type="button"
                onClick={item.onClick}
                className="flex min-w-0 flex-1 gap-3 rounded-md text-left transition-colors hover:bg-m3-primary-selected"
              >
                {content}
              </button>
            ) : (
              <div className="flex min-w-0 flex-1 gap-3">{content}</div>
            )}
          </li>
        )
      })}
    </ol>
  )
}
