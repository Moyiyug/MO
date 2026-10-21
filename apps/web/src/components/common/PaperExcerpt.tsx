import { BookOpen } from 'lucide-react'

import { measurementLabel, splitPaperExcerpt } from '@/lib/paperExcerpt'
import { cn } from '@/lib/utils'
import type { EvidenceItem } from '@/types/evidence'

interface PaperExcerptProps {
  item: Pick<EvidenceItem, 'quote_or_summary' | 'locator' | 'model' | 'dataset' | 'metric' | 'setting'>
  /** Clamp the summary (lists); detail views show it in full. */
  clamp?: boolean
  /** "head" = summary + chips (fits inside a button), "quote" = only the folded quote. */
  part?: 'all' | 'head' | 'quote'
  className?: string
}

/** Paper evidence: Chinese summary first, locator chip, verbatim quote folded away. */
export function PaperExcerpt({ item, clamp = false, part = 'all', className }: PaperExcerptProps) {
  const { summary, quote, mixedRows } = splitPaperExcerpt(item.quote_or_summary)
  const measure = measurementLabel(item)
  const quoteBlock = quote ? (
    <details className="group rounded border border-[var(--mo-line)] bg-muted/40 text-xs">
      <summary className="cursor-pointer select-none px-2 py-1 text-[var(--mo-ink-muted)] hover:text-m3-on-primary-container">原文摘录</summary>
      <blockquote lang="en" className="border-l-2 border-m3-info-line px-3 pb-2 pt-1 italic leading-5 text-[var(--mo-ink)]">
        {quote}
      </blockquote>
    </details>
  ) : null
  if (part === 'quote') return quoteBlock ? <div className={cn('min-w-0', className)}>{quoteBlock}</div> : null
  return (
    <div className={cn('min-w-0 space-y-2', className)}>
      <p className={cn('text-sm leading-6', clamp && 'line-clamp-4')}>{summary}</p>
      <div className="flex flex-wrap items-center gap-1.5 text-xs">
        {item.locator && (
          <span className="inline-flex items-center gap-1 rounded border border-m3-info-line bg-m3-primary-selected px-1.5 py-0.5 text-m3-on-primary-container">
            <BookOpen className="h-3 w-3" aria-hidden />
            {item.locator}
          </span>
        )}
        {measure && (
          <span className="rounded border border-[var(--mo-line)] bg-background px-1.5 py-0.5 text-[var(--mo-ink-muted)]" title={item.setting ?? undefined}>
            论文报告 · {measure}
          </span>
        )}
        {mixedRows && (
          <span className="rounded border border-m3-warn-line bg-m3-warn-surface px-1.5 py-0.5 text-m3-on-warn">数字可能来自表格不同行</span>
        )}
      </div>
      {part === 'all' && quoteBlock}
    </div>
  )
}
