import { OpaqueId } from '@/components/common/OpaqueId'
import { PaperExcerpt } from '@/components/common/PaperExcerpt'
import { shortPlain } from '@/lib/plainExcerpt'
import { useEffect, useRef } from 'react'
import { ExternalLink } from 'lucide-react'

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
}

const STRENGTH_CLASS: Record<string, string> = {
  strong: 'border-emerald-300 bg-emerald-50 text-emerald-900',
  medium: 'border-blue-300 bg-blue-50 text-blue-900',
  weak: 'border-amber-400 bg-amber-50 text-amber-900',
  missing: 'border-red-300 bg-red-50 text-red-900',
}

export function EvidenceList({
  items,
  selectedEvidenceId,
  targetEvidenceId,
  onSelect,
  readerItems = {},
}: EvidenceListProps) {
  const selectedRef = useRef<HTMLButtonElement | null>(null)

  useEffect(() => {
    if (!selectedEvidenceId || selectedEvidenceId !== targetEvidenceId) return
    selectedRef.current?.focus({ preventScroll: true })
    selectedRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [items, selectedEvidenceId, targetEvidenceId])

  if (items.length === 0) {
    return <p className="border border-dashed border-[var(--mo-line)] p-5 text-sm text-[var(--mo-ink-muted)]">没有证据符合当前筛选。</p>
  }

  return (
    <ol className="space-y-3" aria-label="证据列表">
      {items.map((item, index) => {
        const selected = item.id === selectedEvidenceId
        const targeted = item.id === targetEvidenceId
        const source = SOURCE_TYPE_COPY[item.source_type]
        const strength = EVIDENCE_STRENGTH_COPY[item.strength]
        const readerItem = readerItems[item.id]
        return (
          <li key={item.id}>
            <article
              className={cn(
                'border-l-2 border-y border-r border-[var(--mo-line)] bg-background/65 p-4',
                selected && 'border-l-blue-700 bg-blue-50/45',
                targeted && 'ring-1 ring-blue-300',
              )}
              aria-current={selected ? 'true' : undefined}
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs text-blue-700">{readerItem?.reader_ref ?? `E-${String(index + 1).padStart(2, '0')}`}</span>
                <span className="border border-[var(--mo-line)] bg-background px-2 py-0.5 text-xs">{source?.label ?? item.source_type}</span>
                <span className={cn('border px-2 py-0.5 text-xs', STRENGTH_CLASS[item.strength])}>{strength?.label ?? item.strength}</span>
                {targeted && <span className="text-xs text-blue-800">链接目标</span>}
              </div>
              {item.source_type === 'paper' && item.quote_or_summary.includes('\n>') ? (
                <>
                  <button
                    ref={selected ? selectedRef : undefined}
                    type="button"
                    aria-label={readerItem
                      ? `查看证据 ${readerItem.reader_ref}：${readerItem.source_title}`
                      : `查看证据 ${source?.label ?? item.source_type}：${shortPlain(item.quote_or_summary, 80)}`}
                    className="mt-3 block w-full text-left"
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
                className="mt-3 block w-full text-left"
                onClick={() => onSelect(item.id)}
              >
                <p className="text-sm leading-6">{shortPlain(item.quote_or_summary)}</p>
              </button>
              )}
              <div className="mt-3 flex min-w-0 flex-wrap items-center gap-2 text-xs text-[var(--mo-ink-muted)]">
                {readerItem && <span className="font-medium text-[var(--mo-ink)]">{readerItem.source_title}</span>}
                {isExternalEvidenceSource(item.source_uri) ? (
                  <a href={item.source_uri} target="_blank" rel="noreferrer" className="inline-flex min-w-0 max-w-full items-center gap-1 text-blue-800 hover:underline">
                    <span className="truncate">{item.source_uri}</span><ExternalLink className="h-3 w-3 shrink-0" aria-hidden />
                  </a>
                ) : <code className="max-w-full truncate"><OpaqueId value={item.source_uri} label="内部来源" /></code>}
                {item.locator && item.source_type !== 'paper' && <span className="break-all">{item.locator}</span>}
              </div>
            </article>
          </li>
        )
      })}
    </ol>
  )
}
