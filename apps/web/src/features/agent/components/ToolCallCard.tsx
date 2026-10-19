import { ChevronDown, ExternalLink, Wrench } from 'lucide-react'
import { Link } from 'react-router-dom'

import { routePaths } from '@/app/routePaths'

import type { ToolCardModel, ToolCardStatus } from '../presentationModels'
import { safeBusinessText } from '../toolPresentation'

const TOOL_CARD_STATUS_LABEL: Record<ToolCardStatus, string> = {
  proposed: '准备中',
  waiting_user: '等待你确认',
  running: '处理中',
  completed: '已完成',
  failed: '未完成',
  rejected: '已拒绝',
  recorded: '已记录',
}

const TECHNICAL_METADATA_LABELS: Record<string, string> = {
  call_seq: 'call_seq',
  skill_id: 'skill_id',
  skill_version: 'skill_version',
  tool_version: 'tool_version',
  latency_ms: 'latency_ms',
}

export interface ToolCallCardProps {
  model: ToolCardModel
}

function evidenceHref(taskId: string, evidenceId: string): string {
  return `${routePaths.tasks.section(taskId, 'evidence')}#evidence-${encodeURIComponent(evidenceId)}`
}

export function ToolCallCard({ model }: ToolCallCardProps) {
  const label = safeBusinessText(model.label, '处理研究请求')
  const summary = safeBusinessText(
    model.summary,
    '这项研究能力的详情无法安全展示。',
  )
  const nextAction = model.nextAction
    ? safeBusinessText(model.nextAction, '') || null
    : null
  const active = model.status === 'running' || model.status === 'proposed'
  const waiting = model.status === 'waiting_user'
  const failed = model.status === 'failed' || model.status === 'rejected'
  const technicalMetadata = Object.entries(model.technicalMetadata).filter(
    ([key]) => key in TECHNICAL_METADATA_LABELS,
  )

  return (
    <article
      aria-label={`工具操作：${label}`}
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
              {label}
            </h3>
            <p className="mt-1 break-words text-sm text-[var(--mo-ink-muted)]">
              {summary}
            </p>
          </div>
        </div>
        <span className="shrink-0 rounded-full border border-current/20 px-2 py-0.5 text-xs font-medium text-blue-800">
          {TOOL_CARD_STATUS_LABEL[model.status]}
        </span>
      </div>

      {nextAction ? (
        <p className="mt-3 border-l-2 border-blue-300 pl-3 text-sm text-blue-950">
          下一步：{nextAction}
        </p>
      ) : null}

      {model.taskId || model.evidenceIds.length > 0 ? (
        <div className="mt-3 flex min-w-0 flex-wrap gap-2">
          {model.taskId ? (
            <Link
              to={routePaths.tasks.detail(model.taskId)}
              className="inline-flex items-center gap-1 rounded border border-blue-200 bg-blue-50/60 px-2.5 py-1 text-xs font-medium text-blue-800 hover:bg-blue-100"
            >
              打开研究任务
              <ExternalLink aria-hidden="true" className="size-3" />
            </Link>
          ) : null}
          {model.evidenceIds.length > 0 ? (
            <span className="rounded border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs text-slate-600">
              关联证据 {model.evidenceIds.length} 条
            </span>
          ) : null}
          {model.taskId
            ? model.evidenceIds.slice(0, 6).map((evidenceId, index) => (
                <Link
                  key={evidenceId}
                  to={evidenceHref(model.taskId!, evidenceId)}
                  aria-label={`查看证据 ${index + 1}`}
                  className="rounded border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700 hover:border-blue-300 hover:text-blue-800"
                >
                  E{String(index + 1).padStart(2, '0')}
                </Link>
              ))
            : null}
          {model.taskId && model.evidenceIds.length > 6 ? (
            <Link
              to={routePaths.tasks.section(model.taskId, 'evidence')}
              className="rounded border border-dashed border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-600 hover:border-blue-300 hover:text-blue-800"
            >
              查看全部
            </Link>
          ) : null}
        </div>
      ) : null}

      {technicalMetadata.length > 0 ? (
        <details className="mt-3 border-t border-blue-100 pt-2 text-xs text-[var(--mo-ink-muted)]">
          <summary className="inline-flex cursor-pointer list-none items-center gap-1 font-medium hover:text-blue-800">
            <ChevronDown aria-hidden="true" className="size-3.5" />
            技术信息
          </summary>
          <dl className="mt-2 grid min-w-0 grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-1 break-words font-mono text-[0.68rem]">
            {technicalMetadata.map(([key, value]) => (
              <div key={key} className="contents">
                <dt>{TECHNICAL_METADATA_LABELS[key]}</dt>
                <dd>
                  {typeof value === 'string'
                    ? safeBusinessText(value, '—')
                    : (value ?? '—')}
                </dd>
              </div>
            ))}
          </dl>
        </details>
      ) : null}
    </article>
  )
}
