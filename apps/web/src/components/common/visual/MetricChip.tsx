import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

type MetricTone = 'blue' | 'amber' | 'green' | 'red' | 'slate' | 'violet'

interface MetricChipProps {
  label: string
  value?: ReactNode
  icon?: ReactNode
  tone?: MetricTone
  title?: string
  className?: string
}

const TONE_CLASS: Record<MetricTone, string> = {
  blue: 'bg-m3-primary-container text-m3-on-primary-container',
  amber: 'bg-[var(--m3-st-wait-c)] text-[var(--m3-st-wait-o)]',
  green: 'bg-[var(--m3-st-ok-c)] text-[var(--m3-st-ok-o)]',
  red: 'bg-[var(--m3-st-bad-c)] text-[var(--m3-st-bad-o)]',
  slate: 'bg-m3-surface-container-high text-m3-on-surface-variant',
  violet: 'bg-m3-violet-c text-m3-violet-o',
}

export function MetricChip({
  label,
  value,
  icon,
  tone = 'blue',
  title,
  className,
}: MetricChipProps) {
  return (
    <span
      title={title}
      className={cn(
        'inline-flex h-6 max-w-full min-w-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium',
        TONE_CLASS[tone],
        className,
      )}
    >
      {icon && <span className="shrink-0">{icon}</span>}
      {value !== undefined && (
        <span className="shrink-0 text-xs font-semibold tabular-nums">{value}</span>
      )}
      <span className="min-w-0 truncate">{label}</span>
    </span>
  )
}
