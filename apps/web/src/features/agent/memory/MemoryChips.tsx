import { Brain, Check, ChevronDown, Layers, Undo2, X } from 'lucide-react'
import { useState } from 'react'

import type { CompactionRecord, ConversationMemoryItem } from '@/api/conversationMemory'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { SafeMarkdown } from '@/components/common/SafeMarkdown'

/** Divider above the first verbatim message after a compaction; expands to the 9-section summary. */
export function CompactionDivider({ record }: { record: CompactionRecord }) {
  const [open, setOpen] = useState(false)
  const label = record.manual ? '已手动压缩以上对话' : '以上对话已自动压缩'
  const saved = record.pressure_before && record.pressure_after
    ? `约 ${Math.round(record.pressure_before / 100) / 10}k → ${Math.round(record.pressure_after / 100) / 10}k token`
    : null
  return (
    <div className="mo-compact-divider" data-open={open || undefined}>
      <div className="mo-compact-rule">
        <span className="mo-compact-line" aria-hidden="true" />
        <button
          type="button"
          className="mo-compact-pill"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
        >
          <Layers aria-hidden="true" />
          <span>{label}</span>
          <span className="mo-compact-sep" aria-hidden="true">·</span>
          <span className="mo-compact-action">{open ? '收起摘要' : '查看摘要'}</span>
          <ChevronDown aria-hidden="true" className="mo-compact-chevron" />
        </button>
        <span className="mo-compact-line" aria-hidden="true" />
      </div>
      {open ? (
        <section className="mo-compact-summary" aria-label="压缩摘要">
          <p className="mo-compact-note">
            模型此后看到的是这份摘要和之后的原文{saved ? `（${saved}）` : ''}。你仍可以在上方查看完整原文。
          </p>
          <SafeMarkdown markdown={record.summary} className="mo-msg-prose" />
        </section>
      ) : null}
    </div>
  )
}

export interface MemoryChipRowProps {
  items: ConversationMemoryItem[]
  busy?: boolean
  feedback?: Record<string, MemoryActionFeedback>
  onAction: (id: string, action: MemoryAction) => void
  onRead?: (id: string) => void
  onContinue?: (id: string) => void
}

export type MemoryAction = 'confirm' | 'reject' | 'revert' | 'restore'
export type MemoryActionFeedback = {
  state: 'pending' | 'submit-error' | 'unknown' | 'read-error' | 'unmatched' | 'continued'
  action: MemoryAction
}

const actionText: Record<MemoryAction, string> = { confirm: '保存记忆', reject: '拒绝记忆', revert: '撤销记忆', restore: '恢复记忆' }

/** "已记住 · 撤销" chips after the reply that produced them; global proposals ask first. */
export function MemoryChipRow({ items, busy, feedback, onAction, onRead, onContinue }: MemoryChipRowProps) {
  if (items.length === 0) return null
  return (
    <div className="mo-mem-chips" aria-label="本轮记忆">
      {items.map((item) => (
        <MemoryChip key={item.id} item={item} busy={Boolean(busy)} feedback={feedback?.[item.id]} onAction={onAction} onRead={onRead} onContinue={onContinue} />
      ))}
    </div>
  )
}

function MemoryChip({ item, busy, feedback, onAction, onRead, onContinue }: {
  item: ConversationMemoryItem
  busy: boolean
  feedback?: MemoryActionFeedback
  onAction: MemoryChipRowProps['onAction']
  onRead?: MemoryChipRowProps['onRead']
  onContinue?: MemoryChipRowProps['onContinue']
}) {
  const checking = feedback?.state === 'unknown' || feedback?.state === 'read-error' || feedback?.state === 'unmatched' || feedback?.state === 'continued'
  const disabled = busy || checking
  const notice = feedback ? (
    <ActionFeedback className="mo-mem-feedback" state={feedback.state === 'unmatched' || feedback.state === 'continued' ? 'unknown' : feedback.state}
      title={`${actionText[feedback.action]}${feedback.state === 'pending' ? '中'
        : feedback.state === 'submit-error' ? '失败'
          : feedback.state === 'read-error' ? '状态读取失败' : '结果待核对'}`}
      description={feedback.state === 'submit-error' ? '可以在此重新选择操作。'
        : feedback.state === 'continued' ? '前一次操作仍无法确认。这条记忆的操作暂时停用。'
          : feedback.state === 'unmatched' ? '已读取这条记忆，仍无法确认前一次操作。'
            : checking ? '请读取这条记忆的当前状态。' : undefined}
      action={checking ? <div className="mo-mem-propose-actions">
        <button type="button" className="ui-btn ui-btn--secondary ui-btn--sm" disabled={busy} onClick={() => onRead?.(item.id)}>核对记忆状态</button>
        {feedback.state === 'unmatched' ? <button type="button" className="ui-btn ui-btn--secondary ui-btn--sm" disabled={busy} onClick={() => onContinue?.(item.id)}>按已读状态继续</button> : null}
      </div> : undefined}
    />
  ) : null
  if (item.status === 'proposed') {
    return (
      <div className="mo-mem-propose" role="group" aria-label="待确认的记忆">
        <Brain aria-hidden="true" className="mo-mem-icon" />
        <div className="mo-mem-propose-body">
          <p className="mo-mem-propose-title">要记住这条吗？<span>全局记忆 · 以后所有对话都会用到</span></p>
          <p className="mo-mem-text">{item.content}</p>
        </div>
        <div className="mo-mem-propose-actions">
          <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" disabled={disabled} onClick={() => onAction(item.id, 'reject')}>
            <X aria-hidden="true" />不用
          </button>
          <button type="button" className="ui-btn ui-btn--primary ui-btn--sm" disabled={disabled} onClick={() => onAction(item.id, 'confirm')}>
            <Check aria-hidden="true" />记住
          </button>
        </div>
        {notice}
      </div>
    )
  }
  if (item.status === 'rejected') {
    return <span className="mo-mem-chip is-muted"><X aria-hidden="true" /><span className="mo-mem-chip-text">未记住：{item.content}</span></span>
  }
  if (item.status === 'deleted') {
    return <span className="mo-mem-chip is-muted"><Undo2 aria-hidden="true" /><span className="mo-mem-chip-text">已撤销：{item.content}</span></span>
  }
  const verb = item.op === 'update' ? '已更新记忆' : '已记住'
  return (
    <div className="mo-mem-chip">
      <Brain aria-hidden="true" />
      <span className="mo-mem-chip-text">
        <b>{verb}</b>{item.content}
        {item.replaced_content ? <small>替换了：{item.replaced_content}</small> : null}
      </span>
      <button type="button" className="mo-mem-undo" disabled={disabled} aria-label={`撤销：${item.content}`} onClick={() => onAction(item.id, 'revert')}>
        撤销
      </button>
      {notice}
    </div>
  )
}
