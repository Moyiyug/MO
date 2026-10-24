import { relativeTime } from '@/features/notebook/notebookText'
import type { ProposalStage, ProposalSummary } from '@/types/proposal'
import { STAGE_ZH, displayTitle } from './proposalDisplay'

type Variant = 'float' | 'grid'

export function ProposalCard({
  proposal: p,
  variant,
  onOpen,
}: {
  proposal: ProposalSummary
  variant: Variant
  onOpen: (p: ProposalSummary) => void
}) {
  const title = displayTitle(p)
  const summary = p.seed && p.seed !== title ? p.seed : p.direction || ''
  return (
    <button
      type="button"
      className={variant === 'float' ? 'mo-pr-float-card' : 'mo-pr-grid-card'}
      onClick={() => onOpen(p)}
    >
      <strong className="mo-pr-card-title">{title}</strong>
      {variant === 'grid' ? <small className="mo-pr-card-summary">{summary}</small> : null}
      <span className="mo-pr-card-meta">
        <span className="mo-pr-tag">{STAGE_ZH[p.stage as ProposalStage]}</span>
        <time dateTime={String(p.updated_at)}>{relativeTime(p.updated_at)}</time>
      </span>
    </button>
  )
}
