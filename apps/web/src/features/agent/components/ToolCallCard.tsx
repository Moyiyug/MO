import { ChevronDown, ExternalLink, Wrench } from 'lucide-react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'
import type { AgentToolCall } from '@/types/agent'

import { getToolPresentation } from '../toolPresentation'

export interface ToolCallCardProps {
  call: AgentToolCall
}

function evidenceHref(taskId: string, evidenceId: string): string {
  return `${routePaths.tasks.section(taskId, 'evidence')}#evidence-${encodeURIComponent(evidenceId)}`
}

export function ToolCallCard({ call }: ToolCallCardProps) {
  const presentation = getToolPresentation(call)
  const active = call.status === 'running' || call.status === 'proposed'
  const waiting = call.status === 'waiting_user'
  const failed = call.status === 'failed' || call.status === 'rejected'

  return (
    <article
      aria-label={`工具操作：${presentation.label}`}
      className={`min-w-0 border bg-white/75 p-4 shadow-sm transition-[border-color,background-color] duration-200 motion-reduce:transition-none ${
        failed
          ? 'border-red-200'
          : waiting
            ? 'border-amber-300 bg-amber-50/45'
            : 'border-blue-200/90'
      }`}
    >
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 items-start gap-2.5">
          <Wrench
            aria-hidden="true"
            className={`mt-0.5 size-4 shrink-0 text-blue-700 ${active ? 'motion-safe:animate-pulse motion-reduce:animate-none' : ''}`}
          />
          <div className="min-w-0">
            <h3 className="break-words text-sm font-semibold text-[var(--mo-ink)]">
              {presentation.label}
            </h3>
            <p className="mt-1 break-words text-sm text-[var(--mo-ink-muted)]">
              {presentation.summary}
            </p>
          </div>
        </div>
        <span className="shrink-0 rounded-full border border-current/20 px-2 py-0.5 text-xs font-medium text-blue-800">
          {presentation.statusLabel}
        </span>
      </div>

      {presentation.nextAction ? (
        <p className="mt-3 border-l-2 border-blue-300 pl-3 text-sm text-blue-950">
          下一步：{presentation.nextAction}
        </p>
      ) : null}

      {call.task_id || call.evidence_ids.length > 0 ? (
        <div className="mt-3 flex min-w-0 flex-wrap gap-2">
          {call.task_id ? (
            <Link
              to={routePaths.tasks.detail(call.task_id)}
              className="inline-flex items-center gap-1 rounded border border-blue-200 bg-blue-50/60 px-2.5 py-1 text-xs font-medium text-blue-800 hover:bg-blue-100"
            >
              打开研究任务
              <ExternalLink aria-hidden="true" className="size-3" />
            </Link>
          ) : null}
          {call.task_id
            ? call.evidence_ids.map((evidenceId) => (
                <Link
                  key={evidenceId}
                  to={evidenceHref(call.task_id!, evidenceId)}
                  aria-label={`查看证据 ${evidenceId}`}
                  className="rounded border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700 hover:border-blue-300 hover:text-blue-800"
                >
                  查看证据
                </Link>
              ))
            : call.evidence_ids.map((evidenceId) => (
                <span
                  key={evidenceId}
                  className="rounded border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-600"
                >
                  关联证据
                </span>
              ))}
        </div>
      ) : null}

      <details className="mt-3 border-t border-blue-100 pt-2 text-xs text-[var(--mo-ink-muted)]">
        <summary className="inline-flex cursor-pointer list-none items-center gap-1 font-medium hover:text-blue-800">
          <ChevronDown aria-hidden="true" className="size-3.5" />
          技术信息
        </summary>
        <dl className="mt-2 grid min-w-0 grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-1 break-words font-mono text-[0.68rem]">
          {Object.entries(presentation.technicalMetadata).map(([key, value]) => (
            <div key={key} className="contents">
              <dt>{key}</dt>
              <dd>{value ?? '—'}</dd>
            </div>
          ))}
        </dl>
      </details>
    </article>
  )
}
