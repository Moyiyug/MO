import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { MOError } from '@/api/client'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { WaitingGuide } from '@/components/common/visual/WaitingGuide'
import type { WaitingGuideVariant } from '@/components/common/visual/WaitingGuide'

interface EmptyAction {
  label: string
  onClick?: () => void
  to?: string
  href?: string
}

interface QueryStateProps {
  isLoading?: boolean
  isError?: boolean
  error?: Error | null
  /** Callers with cacheable data can retain their mounted content on a refresh failure. */
  hasData?: boolean
  isEmpty?: boolean
  isNoMatch?: boolean
  emptyTitle?: string
  emptyDescription?: string
  /** 空状态下的操作按钮 */
  emptyAction?: EmptyAction
  /** 页面数据已加载但被逻辑阻塞（如 waiting_user 需审批） */
  isBlocked?: boolean
  blockedTitle?: string
  blockedDescription?: string
  blockedAction?: { label: string; onClick: () => void }
  onRetry?: () => void
  /** Loading 状态定制文案 */
  loadingTitle?: string
  loadingDescription?: string
  loadingVariant?: WaitingGuideVariant
  loadingSteps?: string[]
  loadingSkeleton?: ReactNode
  children: ReactNode
}

function isInternalHref(href: string | undefined): href is string {
  return Boolean(href && href.startsWith('/'))
}

function readErrorDescription(error?: Error | null): string {
  if (error instanceof MOError && error.status === 0) return '暂时无法连接 MO 服务。'
  return '暂时无法读取所需数据。'
}

export function QueryState({
  isLoading,
  isError,
  error,
  hasData = false,
  isEmpty,
  isNoMatch,
  emptyTitle,
  emptyDescription,
  emptyAction,
  isBlocked,
  blockedTitle,
  blockedDescription,
  blockedAction,
  onRetry,
  loadingTitle,
  loadingDescription,
  loadingVariant = 'loading',
  loadingSteps,
  loadingSkeleton,
  children,
}: QueryStateProps) {
  if (isLoading && !hasData) {
    if (loadingSkeleton) return <div role="status" aria-label={loadingTitle ?? '加载中'}>{loadingSkeleton}</div>
    return (
      <WaitingGuide
        className="my-12"
        variant={loadingVariant}
        title={loadingTitle ?? '加载中'}
        description={loadingDescription ?? '正在读取数据。'}
        steps={loadingSteps}
      />
    )
  }

  const retry = onRetry ? <Button variant="outline" size="sm" onClick={onRetry}>重试</Button> : null
  if (isError && !hasData) {
    return <ActionFeedback state="read-error" description={readErrorDescription(error)} action={retry} />
  }

  let content = children
  if (isEmpty || isNoMatch) {
    content = (
      <ActionFeedback
        state={isNoMatch ? 'no-match' : 'empty'}
        title={emptyTitle}
        description={emptyDescription}
        action={
          emptyAction ? (
            emptyAction.to || emptyAction.href ? (
              <Button variant="outline" size="sm" asChild>
                {emptyAction.to || isInternalHref(emptyAction.href) ? (
                  <Link to={emptyAction.to ?? emptyAction.href!}>
                    {emptyAction.label}
                  </Link>
                ) : (
                  <a href={emptyAction.href}>{emptyAction.label}</a>
                )}
              </Button>
            ) : (
              <Button variant="outline" size="sm" onClick={emptyAction.onClick}>
                {emptyAction.label}
              </Button>
            )
          ) : undefined
        }
      />
    )
  } else if (isBlocked) {
    content = (
      <ActionFeedback
        state="waiting"
        title={blockedTitle}
        description={blockedDescription}
        action={
          blockedAction ? (
            <Button size="sm" onClick={blockedAction.onClick}>
              {blockedAction.label}
            </Button>
          ) : undefined
        }
      />
    )
  }

  return (
    <>
      {isError && hasData ? <ActionFeedback state="stale" description="仍显示上次读取的内容。" action={retry} /> : null}
      {content}
    </>
  )
}
