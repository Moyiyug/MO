import { useEffect, useRef, type ReactNode } from 'react'
import { AlertCircle, CheckCircle2, ChevronRight, Circle, Loader2, XCircle } from 'lucide-react'

import { NODE_STATUS_COPY } from '@/lib/uiCopy'
import type { NodeStatus } from '@/types/enums'

import { elapsedPhase, formatElapsed, useElapsed } from '../useElapsed'
import type { TimelineItem } from './timelineModel'

interface StepTimelineProps {
  items: TimelineItem[]
  currentNodeId: string | null
  renderApproval?: (item: TimelineItem) => ReactNode
  onOpenDetail: (nodeId: string) => void
}

function statusIcon(status: NodeStatus) {
  const label = NODE_STATUS_COPY[status].label
  if (status === 'completed') return <CheckCircle2 className="h-3.5 w-3.5 text-m3-ok" aria-label={label} />
  if (status === 'running') return <Loader2 className="h-3.5 w-3.5 animate-spin text-m3-primary" aria-label={label} />
  if (status === 'waiting_user') return <AlertCircle className="h-3.5 w-3.5 text-m3-warn" aria-label={label} />
  if (status === 'failed') return <XCircle className="h-3.5 w-3.5 text-m3-error" aria-label={label} />
  return <Circle className="h-3.5 w-3.5 text-m3-muted" aria-label={label} />
}

function TimelineRow({
  item,
  current,
  renderApproval,
  onOpenDetail,
}: {
  item: TimelineItem
  current: boolean
  renderApproval?: (item: TimelineItem) => ReactNode
  onOpenDetail: (nodeId: string) => void
}) {
  const elapsed = useElapsed(elapsedPhase(item.status), item.nodeId)
  const ref = useRef<HTMLLIElement>(null)

  useEffect(() => {
    if (!current) return
    ref.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
  }, [current])

  return (
    <li
      id={`timeline-${item.nodeId}`}
      ref={ref}
      data-status={item.status}
      data-current={current ? 'true' : undefined}
      className="mo-tl-row"
      onClick={(event) => {
        // The whole row opens the step detail; interactive children (logs, approval, links) keep their own clicks.
        if ((event.target as HTMLElement).closest('button, a, summary, details, input, textarea, .mo-timeline-approval')) return
        onOpenDetail(item.nodeId)
      }}
    >
      <span className="m3-tl-dot" data-status={item.status}>{statusIcon(item.status)}</span>
      <div className="min-w-0">
        <div className="flex flex-wrap items-baseline gap-2">
          <span className="m3-tl-title">第 {item.index} 步 · {item.title}</span>
          <span className="m3-badge m3-tl-tool">{item.toolLabel}</span>
          {item.status === 'running' ? <span data-testid="timeline-elapsed">{formatElapsed(elapsed ?? 0)}</span> : null}
          <button type="button" className="mo-tl-detail" onClick={() => onOpenDetail(item.nodeId)}>
            详情
            <ChevronRight aria-hidden="true" />
          </button>
        </div>
        {item.summary ? <p className="m3-tl-summary">{item.summary}</p> : null}
        {current ? (
          <>
            {item.logs.length > 0 ? (
              <ul className="mo-log-surface text-xs">
                {item.logs.map((line) => <li key={line}>{line}</li>)}
              </ul>
            ) : null}
            {item.errorMessage ? <p className="text-m3-error">{item.errorMessage}</p> : null}
            {item.nextAction ? <p className="text-m3-on-warn">{item.nextAction}</p> : null}
          </>
        ) : item.logs.length > 0 ? (
          <details>
            <summary>查看日志（{item.logs.length} 行）</summary>
            <ul className="mo-log-surface text-xs">
              {item.logs.map((line) => <li key={line}>{line}</li>)}
            </ul>
          </details>
        ) : null}
        {item.status === 'waiting_user' && renderApproval ? (
          <div className="mo-timeline-approval">{renderApproval(item)}</div>
        ) : null}
      </div>
    </li>
  )
}

export function StepTimeline({ items, currentNodeId, renderApproval, onOpenDetail }: StepTimelineProps) {
  return (
    <ol className="mo-timeline" aria-label="执行步骤">
      {items.map((item) => (
        <TimelineRow
          key={item.stepId}
          item={item}
          current={item.nodeId === currentNodeId}
          renderApproval={renderApproval}
          onOpenDetail={onOpenDetail}
        />
      ))}
    </ol>
  )
}
