import { useEffect, useRef, useState } from 'react'
import { Check, Copy } from 'lucide-react'

import { CONFIDENCE_LABEL, confidenceDots, confidenceOf } from '@/lib/confidence'
import { isExternalEvidenceSource } from '@/lib/evidenceIndex'
import { toPlainText } from '@/lib/plainExcerpt'
import { SOURCE_TYPE_COPY } from '@/lib/uiCopy'
import type { ReportEvidenceIndexItem } from '@/types'

const COVERAGE_LABEL = { abstract: '仅摘要', fulltext: '已读全文' } as const
const RELATIONSHIP_LABEL = { contradiction: '与结论冲突', gap: '证据缺口' } as const

export interface EvidenceCardProps {
  item: ReportEvidenceIndexItem
  /** 例：论文角色「原始论文」。没有就不显示。 */
  roleLabel?: string
  /** 有值才显示「仅摘要 / 已读全文」。 */
  coverage?: 'abstract' | 'fulltext'
  /** 在右栏里被选中。 */
  active?: boolean
  /** 面板里的唯一序号（与正文上标一致）；不传则退回 reader_ref。 */
  number?: number
  /** 默认 200。 */
  maxExcerptChars?: number
  /** 「在证据页查看」。 */
  onOpen?: () => void
}

export function EvidenceCard({
  item,
  roleLabel,
  coverage,
  active,
  number,
  maxExcerptChars = 200,
  onOpen,
}: EvidenceCardProps) {
  const [expanded, setExpanded] = useState(false)
  const [copied, setCopied] = useState(false)
  const resetTimer = useRef<number | null>(null)
  const external = isExternalEvidenceSource(item.source_uri)
  const level = confidenceOf(item.strength)
  const dots = confidenceDots(level)
  const confidenceText = `置信度：${CONFIDENCE_LABEL[level]}`
  const plain = toPlainText(item.excerpt)
  const long = plain.length > maxExcerptChars
  const shown = expanded || !long ? plain : `${plain.slice(0, maxExcerptChars)}…`
  const sourceLabel = SOURCE_TYPE_COPY[item.source_type]?.label
  const relationLabel = item.relationship === 'support' ? undefined : RELATIONSHIP_LABEL[item.relationship]

  useEffect(() => () => {
    if (resetTimer.current !== null) window.clearTimeout(resetTimer.current)
  }, [])

  function copyId() {
    void navigator.clipboard?.writeText(item.evidence_id)
    setCopied(true)
    if (resetTimer.current !== null) window.clearTimeout(resetTimer.current)
    resetTimer.current = window.setTimeout(() => setCopied(false), 1500)
  }

  return (
    <article className="mo-evidence-card" data-active={active || undefined}>
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="font-mono text-xs">[{number ?? item.reader_ref}]</span>
        {external ? (
          <a href={item.source_uri} target="_blank" rel="noreferrer" className="font-medium">{item.source_title}</a>
        ) : (
          <span className="font-medium">{item.source_title}</span>
        )}
      </div>
      <div className="mt-2 flex flex-wrap gap-2 text-xs">
        {sourceLabel ? <span>{sourceLabel}</span> : null}
        {roleLabel ? <span>{roleLabel}</span> : null}
        {coverage ? <span>{COVERAGE_LABEL[coverage]}</span> : null}
        {relationLabel ? <span>{relationLabel}</span> : null}
      </div>
      <p className={expanded ? 'mt-2' : 'mt-2 line-clamp-3'}>{shown}</p>
      {long ? (
        <button type="button" aria-expanded={expanded} onClick={() => setExpanded((value) => !value)}>
          {expanded ? '收起' : '展开'}
        </button>
      ) : null}
      {item.locator ? <p className="text-xs text-[var(--mo-ink-muted)]">{item.locator}</p> : null}
      <div className="mt-2 flex items-center justify-between gap-2">
        <p aria-label={confidenceText}>
          <span className="mo-evidence-dots" aria-hidden="true">
            {[0, 1, 2].map((index) => <i key={index} data-on={index < dots ? '' : undefined} />)}
          </span>
          {' '}
          {confidenceText}
        </p>
        <button type="button" aria-label="复制引用 ID" title="复制引用 ID" onClick={copyId}>
          {copied ? <Check className="h-3.5 w-3.5" aria-hidden /> : <Copy className="h-3.5 w-3.5" aria-hidden />}
        </button>
      </div>
      {onOpen ? (
        <div className="text-right">
          <button type="button" onClick={onOpen}>在证据页查看</button>
        </div>
      ) : null}
    </article>
  )
}
