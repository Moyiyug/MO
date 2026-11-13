import * as React from 'react'
import { Slot } from '@radix-ui/react-slot'
import { cva, type VariantProps } from 'class-variance-authority'

import { cn } from '@/lib/utils'

/**
 * MO buttons (design system v4, AUDIT §2.1): three looks × two sizes, all pills.
 * - primary (`default`): cobalt, at most one per region
 * - secondary (`outline` / `secondary`): white + 1px line
 * - ghost: no fill, 6% ink on hover
 * - ink: only the floating "add note"; danger: only inside confirm dialogs
 * Sizes: 36px page-level (`default`), 32px inline (`sm`), 40px hero (`lg`), 32px round icon (`icon`).
 */
const buttonVariants = cva('ui-btn', {
  variants: {
    variant: {
      default: 'ui-btn--primary',
      primary: 'ui-btn--primary',
      outline: 'ui-btn--secondary',
      secondary: 'ui-btn--secondary',
      ghost: 'ui-btn--ghost',
      ink: 'ui-btn--ink',
      tint: 'ui-btn--tint',
      destructive: 'ui-btn--danger',
      link: 'ui-btn--link',
    },
    size: {
      default: '',
      sm: 'ui-btn--sm',
      lg: 'ui-btn--lg',
      icon: 'ui-btn--icon',
      'icon-md': 'ui-btn--icon-md',
    },
  },
  defaultVariants: {
    variant: 'default',
    size: 'default',
  },
})

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, type, ...props }, ref) => {
    const Comp = asChild ? Slot : 'button'
    return (
      <Comp
        className={cn(buttonVariants({ variant, size, className }))}
        ref={ref}
        type={asChild ? type : type ?? 'button'}
        {...props}
      />
    )
  },
)
Button.displayName = 'Button'

// eslint-disable-next-line react-refresh/only-export-components
export { Button, buttonVariants }
