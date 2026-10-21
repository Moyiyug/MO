import { ExternalLink } from 'lucide-react'

import { cn } from '@/lib/utils'
import { EVIDENCE_STRENGTH_COPY, SOURCE_TYPE_COPY } from '@/lib/uiCopy'
import type { EvidenceItem } from '@/types/evidence'

interface EvidenceMarkerProps {
  label: string
  item?: EvidenceItem
  onClick?: () => void
  className?: string
}

const STRENGTH_CLASS: Record<string, string> = {
  strong: 'border-m3-ok-line bg-m3-ok-surface text-m3-on-ok',
  medium: 'border-m3-info-line bg-m3-primary-selected text-m3-on-primary-container',
  weak: 'border-m3-warn-line bg-m3-warn-surface text-m3-on-warn',
  missing: 'border-m3-error-line bg-m3-error-surface text-m3-on-error-container',
}

export function EvidenceMarker({
  label,
  item,
  onClick,
  className,
}: EvidenceMarkerProps) {
  const strengthCopy = item ? EVIDENCE_STRENGTH_COPY[item.strength] : null
  const sourceCopy = item ? SOURCE_TYPE_COPY[item.source_type] : null
  const markerClass =
    (item && STRENGTH_CLASS[item.strength]) ||
    'border-m3-outline-variant bg-m3-surface-container-low text-m3-on-surface-variant'
  const title = item
    ? `${label} | ${sourceCopy?.label ?? item.source_type} | ${strengthCopy?.label ?? item.strength} | ${item.id}`
    : label

  const content = (
    <>
      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-current opacity-70" aria-hidden />
      <span className="min-w-0 truncate">{label}</span>
      {strengthCopy && <span className="shrink-0 opacity-75">{strengthCopy.label}</span>}
      {item?.source_uri?.startsWith('http') && (
        <ExternalLink className="h-3 w-3 shrink-0 opacity-60" aria-hidden />
      )}
    </>
  )

  if (onClick) {
    return (
      <button
        type="button"
        onClick={onClick}
        title={title}
        className={cn(
          'inline-flex max-w-full items-center gap-1.5 rounded-md border px-2 py-1 text-xs transition-colors hover:border-m3-info-line hover:text-m3-on-primary-container',
          markerClass,
          className,
        )}
      >
        {content}
      </button>
    )
  }

  return (
    <span
      title={title}
      className={cn(
        'inline-flex max-w-full items-center gap-1.5 rounded-md border px-2 py-1 text-xs',
        markerClass,
        className,
      )}
    >
      {content}
    </span>
  )
}
