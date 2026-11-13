import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

export function WorkspaceHeader({
  title,
  titleHint,
  leading,
  description,
  actions,
  titleEditor,
  className,
  titleClassName,
}: {
  title: ReactNode
  titleHint?: string
  leading?: ReactNode
  description?: ReactNode
  actions?: ReactNode
  titleEditor?: ReactNode
  className?: string
  titleClassName?: string
}) {
  return (
    <header className={cn('m3-workspace-header', className)}>
      {leading}
      <div className="m3-workspace-heading">
        <h1 className={cn('m3-page-title', titleEditor && 'sr-only', titleClassName)} title={titleHint}>{title}</h1>
        {titleEditor}
        {description}
      </div>
      {actions}
    </header>
  )
}
