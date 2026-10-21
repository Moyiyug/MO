import * as React from 'react'
import { cva, type VariantProps } from 'class-variance-authority'

import { cn } from '@/lib/utils'

const badgeVariants = cva(
  'inline-flex min-h-5 items-center gap-1 rounded-full border border-transparent px-2 py-px text-[11.5px] font-medium leading-4 whitespace-nowrap transition-colors focus:outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--m3-primary)]',
  {
    variants: {
      variant: {
        default:
          'bg-m3-primary text-m3-on-primary',
        secondary:
          'bg-m3-secondary-container text-m3-on-secondary-container',
        destructive:
          'bg-m3-error-container text-m3-on-error-container',
        outline: 'bg-m3-surface-container-high text-m3-on-surface-variant',
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  },
)

export interface BadgeProps
  extends React.HTMLAttributes<HTMLDivElement>,
    VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return (
    <div className={cn(badgeVariants({ variant }), className)} {...props} />
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export { Badge, badgeVariants }
