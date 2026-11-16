import { Check, ChevronDown, ExternalLink } from 'lucide-react'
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
      className={`mo-tool-row min-w-0 ${failed ? 'is-failed' : waiting ? 'is-waiting' : active ? 'is-active' : ''}`}
    >
      <details open={failed || waiting}>
        <summary className="mo-tool-row-summary">
          <span className="mo-tool-dot" aria-hidden="true">{active || waiting || failed ? <i /> : <Check />}</span>
          <h3 className="min-w-0 truncate">{active ? `正在调用 ${label}` : label}</h3>
          <span className="mo-tool-row-status">{TOOL_CARD_STATUS_LABEL[model.status]}</span>
          <ChevronDown aria-hidden="true" className="mo-tool-row-chevron size-3.5 shrink-0" />
        </summary>
        <div className="mo-tool-row-body">
          <p className="break-words">{summary}</p>
          {nextAction ? (
            <p className="mt-1.5 rounded-[var(--m3-r-sm)] bg-m3-surface-container-low px-2.5 py-1.5">
              下一步：{nextAction}
            </p>
          ) : null}
          {model.taskId || model.evidenceIds.length > 0 ? (
            <div className="mt-2 flex min-w-0 flex-wrap gap-1.5">
              {model.taskId ? (
                <Link
                  to={routePaths.tasks.detail(model.taskId)}
                  className="mo-chip-link"
                >
                  打开研究任务
                  <ExternalLink aria-hidden="true" className="size-3" />
                </Link>
              ) : null}
              {model.evidenceIds.length > 0 ? (
                <span className="mo-chip-muted">关联证据 {model.evidenceIds.length} 条</span>
              ) : null}
              {model.taskId
                ? model.evidenceIds
                    .filter((evidenceId) => !evidenceId.startsWith('nbchunk:'))
                    .slice(0, 6)
                    .map((evidenceId, index) => (
                      <Link
                        key={evidenceId}
                        to={evidenceHref(model.taskId!, evidenceId)}
                        aria-label={`查看证据 ${index + 1}`}
                        className="mo-chip-link"
                      >
                        E{String(index + 1).padStart(2, '0')}
                      </Link>
                    ))
                : null}
            </div>
          ) : null}
          {technicalMetadata.length > 0 ? (
            <details className="mt-2 text-[0.68rem]">
              <summary className="cursor-pointer list-none font-medium hover:text-[var(--mo-cobalt)]">
                技术信息
              </summary>
              <dl className="mt-1 grid min-w-0 grid-cols-[max-content_minmax(0,1fr)] gap-x-3 gap-y-0.5 break-words font-mono">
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
        </div>
      </details>
      {model.reproRunId ? <Link to={`/repro/${encodeURIComponent(model.reproRunId)}`} className="m3-btn m3-btn--text">
        打开复现工作台 <ExternalLink aria-hidden="true" className="size-3" />
      </Link> : null}
    </article>
  )
}
