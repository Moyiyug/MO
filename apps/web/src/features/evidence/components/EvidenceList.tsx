import { OpaqueId } from '@/components/common/OpaqueId'
import { PaperExcerpt } from '@/components/common/PaperExcerpt'
import { shortPlain } from '@/lib/plainExcerpt'
import { useEffect, useRef } from 'react'
import { BookOpen, Brain, Code2, ExternalLink, FileText, Globe, Terminal, UserCheck, type LucideIcon } from 'lucide-react'

import { isExternalEvidenceSource } from '@/lib/evidenceIndex'
import { cn } from '@/lib/utils'
import { EVIDENCE_STRENGTH_COPY, SOURCE_TYPE_COPY } from '@/lib/uiCopy'
import type { EvidenceItem } from '@/types'
import type { ReportEvidenceIndexItem } from '@/types'

interface EvidenceListProps {
  items: EvidenceItem[]
  selectedEvidenceId?: string
  targetEvidenceId?: string | null
  onSelect: (evidenceId: string) => void
  readerItems?: Readonly<Record<string, ReportEvidenceIndexItem>>
  evidenceNumbers?: Readonly<Record<string, string>>
}

const STRENGTH_CLASS: Record<string, string> = {
  strong: 'm3-badge--ok',
  medium: 'm3-badge--run',
  weak: 'm3-badge--wait',
  missing: 'm3-badge--bad',
}

const SOURCE_LEAD: Record<string, { icon: LucideIcon; hue: string }> = {
  repo_file: { icon: Code2, hue: 'm3-hue-code' },
  paper: { icon: FileText, hue: 'm3-hue-amber' },
  web: { icon: Globe, hue: 'm3-hue-blue' },
  run_log: { icon: Terminal, hue: 'm3-hue-teal' },
  user_confirmation: { icon: UserCheck, hue: 'm3-hue-green' },
  model_inference: { icon: Brain, hue: 'm3-hue-violet' },
}

export function EvidenceList({
  items,
  selectedEvidenceId,
  targetEvidenceId,
  onSelect,
  readerItems = {},
  evidenceNumbers = {},
}: EvidenceListProps) {
  const selectedRef = useRef<HTMLButtonElement | null>(null)

  useEffect(() => {
    if (!selectedEvidenceId || selectedEvidenceId !== targetEvidenceId) return
    selectedRef.current?.focus({ preventScroll: true })
    selectedRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [selectedEvidenceId, targetEvidenceId])

  if (items.length === 0) {
    return <p className="m3-evi-empty">没有证据符合当前筛选。</p>
  }

  return (
    <ol className="m3-evi-list" aria-label="证据列表">
      {items.map((item, index) => {
        const selected = item.id === selectedEvidenceId
        const targeted = item.id === targetEvidenceId
        const source = SOURCE_TYPE_COPY[item.source_type]
        const strength = EVIDENCE_STRENGTH_COPY[item.strength]
        const readerItem = readerItems[item.id]
        const lead = SOURCE_LEAD[item.source_type] ?? { icon: BookOpen, hue: 'm3-hue-primary' }
        const LeadIcon = lead.icon
        return (
          <li key={item.id}>
            <article
              className={cn('m3-evi-item', selected && 'is-selected', targeted && 'is-target')}
              aria-current={selected ? 'true' : undefined}
            >
              <span className={cn('m3-lead m3-lead--sm', lead.hue)} aria-hidden><LeadIcon /></span>
              <div className="min-w-0">
              <div className="m3-evi-meta">
                <span className="m3-evi-ref">{readerItem?.reader_ref ?? evidenceNumbers[item.id] ?? `E-${String(index + 1).padStart(2, '0')}`}</span>
                <span className="m3-evi-src">{source?.label ?? item.source_type}</span>
                <span className={cn('m3-badge', STRENGTH_CLASS[item.strength])}>{strength?.label ?? item.strength}</span>
                {targeted && <span className="m3-evi-target">链接目标</span>}
              </div>
              {item.source_type === 'paper' && item.quote_or_summary.includes('\n>') ? (
                <>
                  <button
                    ref={selected ? selectedRef : undefined}
                    type="button"
                    aria-label={readerItem
                      ? `查看证据 ${readerItem.reader_ref}：${readerItem.source_title}`
                      : `查看证据 ${source?.label ?? item.source_type}：${shortPlain(item.quote_or_summary, 80)}`}
                    className="m3-evi-open"
                    onClick={() => onSelect(item.id)}
                  >
                    <PaperExcerpt item={item} clamp part="head" />
                  </button>
                  <PaperExcerpt item={item} part="quote" className="mt-2" />
                </>
              ) : (
              <button
                ref={selected ? selectedRef : undefined}
                type="button"
                aria-label={readerItem
                  ? `查看证据 ${readerItem.reader_ref}：${readerItem.source_title}`
                  : `查看证据 ${source?.label ?? item.source_type}：${shortPlain(item.quote_or_summary, 80)}`}
                className="m3-evi-open"
                onClick={() => onSelect(item.id)}
              >
                <p className="m3-evi-text">{shortPlain(item.quote_or_summary)}</p>
              </button>
              )}
              <div className="m3-evi-foot">
                {readerItem && <span className="m3-evi-title">{readerItem.source_title}</span>}
                {isExternalEvidenceSource(item.source_uri) ? (
                  <a href={item.source_uri} target="_blank" rel="noreferrer" className="m3-evi-link">
                    <span className="truncate">{item.source_uri}</span><ExternalLink className="h-3 w-3 shrink-0" aria-hidden />
                  </a>
                ) : <code className="max-w-full truncate"><OpaqueId value={item.source_uri} label="内部来源" /></code>}
                {item.locator && item.source_type !== 'paper' && <span className="break-all">{item.locator}</span>}
              </div>
              </div>
            </article>
          </li>
        )
      })}
    </ol>
  )
}
