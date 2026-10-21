import { AlertTriangle, RotateCcw } from 'lucide-react'

import { MOError } from '@/api/client'
import { Button } from '@/components/ui/button'
import type { AgentToolError } from '@/types/agent'

import { safeBusinessText } from '../toolPresentation'

export interface AgentErrorCardProps {
  error: AgentToolError | MOError | unknown
  onRecover?: () => void
  recoverLabel?: string
}

export function AgentErrorCard({
  error,
  onRecover,
  recoverLabel = '重试',
}: AgentErrorCardProps) {
  const isMOError = error instanceof MOError
  const candidate =
    typeof error === 'object' && error !== null
      ? (error as Partial<AgentToolError>)
      : {}
  const code = safeBusinessText(
    isMOError ? error.errorCode : candidate.code,
    'AGENT_REQUEST_FAILED',
  )
  const message = isMOError
    ? '请求未能完成。'
    : safeBusinessText(candidate.message, '请求未能完成。')
  const resolution = safeBusinessText(
    isMOError ? error.resolution : candidate.resolution,
    '请刷新会话状态后重试。',
  )
  const retryable = isMOError ? error.retryable : candidate.retryable

  return (
    <section
      role="alert"
      className="mo-agent-turn-error min-w-0 text-sm"
    >
      <div className="flex min-w-0 items-start gap-3">
        <AlertTriangle aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-m3-error" />
        <div className="min-w-0 space-y-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <strong className="text-m3-on-error-container">请求处理失败</strong>
            <span className="rounded border border-m3-error-line bg-white/70 px-1.5 py-0.5 font-mono text-[0.68rem] text-m3-on-error-container">
              {code}
            </span>
          </div>
          <p className="break-words text-m3-on-error-container">{message}</p>
          <p className="break-words text-m3-on-error-container">建议：{resolution}</p>
          {retryable !== undefined && !onRecover ? (
            <p className="flex items-center gap-1.5 text-xs font-medium text-m3-error">
              <RotateCcw aria-hidden="true" className="size-3.5" />
              {retryable ? '可以重试' : '需要先处理上述问题'}
            </p>
          ) : null}
          {onRecover && retryable !== false ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={onRecover}
              aria-label={recoverLabel}
              className="border-m3-error-line bg-white/70 text-m3-on-error-container hover:bg-m3-error-container hover:text-m3-on-error-container"
            >
              <RotateCcw aria-hidden="true" />
              {recoverLabel}
            </Button>
          ) : null}
        </div>
      </div>
    </section>
  )
}
