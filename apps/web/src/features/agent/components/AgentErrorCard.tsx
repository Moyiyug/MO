import { AlertTriangle, RotateCcw } from 'lucide-react'

import { MOError } from '@/api/client'
import type { AgentToolError } from '@/types/agent'

import { safeBusinessText } from '../toolPresentation'

export interface AgentErrorCardProps {
  error: AgentToolError | MOError | unknown
}

export function AgentErrorCard({ error }: AgentErrorCardProps) {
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
      className="min-w-0 border border-red-200 bg-red-50/70 p-4 text-sm shadow-sm"
    >
      <div className="flex min-w-0 items-start gap-3">
        <AlertTriangle aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-red-700" />
        <div className="min-w-0 space-y-2">
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <strong className="text-red-950">请求处理失败</strong>
            <span className="rounded border border-red-200 bg-white/70 px-1.5 py-0.5 font-mono text-[0.68rem] text-red-800">
              {code}
            </span>
          </div>
          <p className="break-words text-red-950">{message}</p>
          <p className="break-words text-red-800">建议：{resolution}</p>
          {retryable !== undefined ? (
            <p className="flex items-center gap-1.5 text-xs font-medium text-red-700">
              <RotateCcw aria-hidden="true" className="size-3.5" />
              {retryable ? '可以重试' : '需要先处理上述问题'}
            </p>
          ) : null}
        </div>
      </div>
    </section>
  )
}
