import { toPlainText } from '@/lib/plainExcerpt'

export interface SplitExcerpt {
  /** Chinese summary (or the whole text when there is no quote block). */
  summary: string
  /** Verbatim source sentence(s), original language; empty when absent. */
  quote: string
  /** True when the summary carries the backend's table-misparse warning. */
  mixedRows: boolean
}

const MIXED_ROW_MARK = '⚠ 这几个数字在原文中不在同一行'

/**
 * Paper evidence is stored as "中文摘要\n> verbatim quote" (PaperQA and the paper
 * scout). Split it so the card can show the summary first and the quote apart.
 */
export function splitPaperExcerpt(raw: string): SplitExcerpt {
  const text = raw ?? ''
  const at = text.search(/\n>\s?/)
  const head = at >= 0 ? text.slice(0, at) : text
  const tail = at >= 0 ? text.slice(at).replace(/^\n>\s?/, '').replace(/\n>\s?/g, ' ') : ''
  return {
    summary: toPlainText(head),
    quote: tail.replace(/\s+/g, ' ').trim(),
    mixedRows: head.includes(MIXED_ROW_MARK),
  }
}

/** "YOLOv8x · MS COCO · AP" for a paper-reported measurement, or null. */
export function measurementLabel(item: {
  model?: string | null
  dataset?: string | null
  metric?: string | null
  setting?: string | null
}): string | null {
  const bits = [item.model, item.dataset, item.metric].filter((b): b is string => Boolean(b && b.trim()))
  return bits.length >= 2 ? bits.join(' · ') : null
}
