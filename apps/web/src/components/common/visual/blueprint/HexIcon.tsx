import type { CSSProperties } from 'react'

import { cn } from '@/lib/utils'

export type HexTone = 'blue' | 'blue-outline' | 'amber' | 'red' | 'grey'

interface HexIconProps {
  tone?: HexTone
  size?: number
  className?: string
  children?: React.ReactNode
}

/** 六边形图标底：clip-path 实现，颜色由 data-tone 在 CSS 中定义。 */
export function HexIcon({ tone = 'blue', size = 28, className, children }: HexIconProps) {
  return (
    <span
      aria-hidden="true"
      className={cn('mo-hex', className)}
      data-tone={tone}
      style={{ '--mo-hex-size': `${size}px` } as CSSProperties}
    >
      {children}
    </span>
  )
}
