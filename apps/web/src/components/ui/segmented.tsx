import { useRef, type KeyboardEvent, type ReactNode } from 'react'

import { cn } from '@/lib/utils'

export interface SegmentedOption<T extends string> {
  value: T
  label: ReactNode
  icon?: ReactNode
  /** Accessible name when the label is not plain text. */
  ariaLabel?: string
  title?: string
}

/** Single-selection radio group with one tab stop. */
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
  const buttons = useRef<(HTMLButtonElement | null)[]>([])

  function navigate(event: KeyboardEvent<HTMLButtonElement>, current: number) {
    let next: number
    switch (event.key) {
      case 'ArrowRight':
      case 'ArrowDown':
        next = (current + 1) % options.length
        break
      case 'ArrowLeft':
      case 'ArrowUp':
        next = (current - 1 + options.length) % options.length
        break
      default:
        return
    }
    event.preventDefault()
    buttons.current[next]?.focus()
    if (options[next].value !== value) onChange(options[next].value)
  }
  return (
    <div
      role="radiogroup"
      aria-label={ariaLabel}
      className={cn('ui-seg', size === 'sm' && 'ui-seg--sm', className)}
      style={{ '--seg-n': options.length, '--seg-i': index } as React.CSSProperties}
    >
      <span className="ui-seg-thumb" aria-hidden="true" />
      {options.map((option, optionIndex) => (
        <button
          key={option.value}
          type="button"
          role="radio"
          ref={(button) => { buttons.current[optionIndex] = button }}
          tabIndex={optionIndex === index ? 0 : -1}
          aria-checked={option.value === value}
          aria-label={option.ariaLabel}
          title={option.title}
          disabled={disabled}
          onClick={() => option.value !== value && onChange(option.value)}
          onKeyDown={(event) => navigate(event, optionIndex)}
        >
          {option.icon}
          {option.label}
        </button>
      ))}
    </div>
  )
}
