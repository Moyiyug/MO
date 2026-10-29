import { Brain, Check, ChevronDown, Layers, Undo2, X } from 'lucide-react'
import { useState } from 'react'

import type { CompactionRecord, ConversationMemoryItem } from '@/api/conversationMemory'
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
  busyId?: string | null
  onAction: (id: string, action: 'confirm' | 'reject' | 'revert' | 'restore') => void
}

/** "已记住 · 撤销" chips after the reply that produced them; global proposals ask first. */
export function MemoryChipRow({ items, busyId, onAction }: MemoryChipRowProps) {
  if (items.length === 0) return null
  return (
    <div className="mo-mem-chips" aria-label="本轮记忆">
      {items.map((item) => (
        <MemoryChip key={item.id} item={item} busy={busyId === item.id} onAction={onAction} />
      ))}
    </div>
  )
}

function MemoryChip({ item, busy, onAction }: { item: ConversationMemoryItem; busy: boolean; onAction: MemoryChipRowProps['onAction'] }) {
  if (item.status === 'proposed') {
    return (
      <div className="mo-mem-propose" role="group" aria-label="待确认的记忆">
        <Brain aria-hidden="true" className="mo-mem-icon" />
        <div className="mo-mem-propose-body">
          <p className="mo-mem-propose-title">要记住这条吗？<span>全局记忆 · 以后所有对话都会用到</span></p>
          <p className="mo-mem-text">{item.content}</p>
        </div>
        <div className="mo-mem-propose-actions">
          <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" disabled={busy} onClick={() => onAction(item.id, 'reject')}>
            <X aria-hidden="true" />不用
          </button>
          <button type="button" className="ui-btn ui-btn--primary ui-btn--sm" disabled={busy} onClick={() => onAction(item.id, 'confirm')}>
            <Check aria-hidden="true" />记住
          </button>
        </div>
      </div>
    )
  }
  if (item.status === 'rejected') {
    return <span className="mo-mem-chip is-muted" title={item.content}><X aria-hidden="true" />未记住：{item.content}</span>
  }
  if (item.status === 'deleted') {
    return <span className="mo-mem-chip is-muted" title={item.content}><Undo2 aria-hidden="true" />已撤销：{item.content}</span>
  }
  const verb = item.op === 'update' ? '已更新记忆' : '已记住'
  const title = item.replaced_content ? `${item.content}\n（替换了：${item.replaced_content}）` : item.content
  return (
    <span className="mo-mem-chip" title={title}>
      <Brain aria-hidden="true" />
      <span className="mo-mem-chip-text"><b>{verb}</b>{item.content}</span>
      <span className="mo-mem-sep" aria-hidden="true">·</span>
      <button type="button" className="mo-mem-undo" disabled={busy} aria-label={`撤销：${item.content}`} onClick={() => onAction(item.id, 'revert')}>
        撤销
      </button>
    </span>
  )
}
