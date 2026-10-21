import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

export interface SegmentedOption<T extends string> {
  value: T
  label: ReactNode
  icon?: ReactNode
  /** Accessible name when the label is not plain text. */
  ariaLabel?: string
  title?: string
}

/** Apple-style segmented control (AUDIT M5): a white thumb slides to the checked option (320ms spring). */
export function Segmented<T extends string>({
  options,
  value,
  onChange,
  ariaLabel,
  size = 'md',
  className,
  disabled,
}: {
  options: SegmentedOption<T>[]
  value: T
  onChange: (value: T) => void
  ariaLabel: string
  size?: 'sm' | 'md'
  className?: string
  disabled?: boolean
}) {
  const index = Math.max(0, options.findIndex((option) => option.value === value))
  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      className={cn('ui-seg', size === 'sm' && 'ui-seg--sm', className)}
      style={{ '--seg-n': options.length, '--seg-i': index } as React.CSSProperties}
    >
      <span className="ui-seg-thumb" aria-hidden="true" />
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          aria-checked={option.value === value}
          aria-label={option.ariaLabel}
          title={option.title}
          disabled={disabled}
          onClick={() => option.value !== value && onChange(option.value)}
          onKeyDown={(event) => {
            if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return
            event.preventDefault()
            const step = event.key === 'ArrowRight' ? 1 : -1
            const next = options[(index + step + options.length) % options.length]
            onChange(next.value)
          }}
        >
          {option.icon}
          {option.label}
        </button>
      ))}
    </div>
  )
}
