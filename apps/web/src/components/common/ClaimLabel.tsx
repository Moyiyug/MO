import { Badge } from '@/components/ui/badge'
import { cn } from '@/lib/utils'
import { CLAIM_LABEL_COPY } from '@/lib/uiCopy'
import type { ClaimLabel as ClaimLabelType } from '@/types/enums'

const CLAIM_STYLES: Record<ClaimLabelType, string> = {
  fact: 'bg-[var(--m3-st-ok-c)] text-[var(--m3-st-ok-o)]',
  inference: 'bg-m3-primary-container text-m3-on-primary-container',
  recommendation: 'bg-m3-violet-c text-m3-violet-o',
  pending: 'bg-[var(--m3-st-wait-c)] text-[var(--m3-st-wait-o)]',
}

interface ClaimLabelProps {
  label: ClaimLabelType
  className?: string
}

export function ClaimLabel({ label, className }: ClaimLabelProps) {
  const copy = CLAIM_LABEL_COPY[label]
  const text = copy?.label ?? label

  return (
    <Badge
      variant="outline"
      className={cn(
        'font-medium',
        CLAIM_STYLES[label],
        className,
      )}
      aria-label={`论断标签：${text}`}
    >
      {text}
    </Badge>
  )
}
