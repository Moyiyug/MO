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
  const stage = p.stage as ProposalStage
  return (
    <button
      type="button"
      data-stage={stage}
      className={`${variant === 'float' ? 'mo-pr-float-card' : 'mo-pr-grid-card'} is-stage-${stage}`}
      onClick={() => onOpen(p)}
    >
      <strong className="mo-pr-card-title">{title}</strong>
      <span className="mo-pr-card-meta">
        <span className={`mo-pr-tag is-stage-${stage}`}>{STAGE_ZH[stage]}</span>
        <time dateTime={String(p.updated_at)}>{relativeTime(p.updated_at)}</time>
      </span>
    </button>
  )
}
