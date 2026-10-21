import type { InputHTMLAttributes } from 'react'

import { cn } from '@/lib/utils'

/** 18px checkbox whose tick draws itself (AUDIT M13). Native input underneath for a11y and tests. */
export function Check({ className, ...props }: Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>) {
  return (
    <span className={cn('ui-check', className)}>
      <input type="checkbox" {...props} />
      <svg viewBox="0 0 16 16" aria-hidden="true">
        <path d="M3.5 8.4 6.6 11.4 12.6 4.8" />
      </svg>
    </span>
  )
}
