import { ArrowRight, ArrowUpRight, FileText } from 'lucide-react'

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
  const fullTitle = (p.title || '').trim()
  const displayedTitle = !fullTitle || /^开题[：:]/.test(fullTitle) ? (p.seed || '').trim() || title : fullTitle
  const stage = p.stage as ProposalStage
  const stageZh = p.mode === 'discussion' ? '研究讨论' : STAGE_ZH[stage]
  const continueHint = p.mode === 'discussion' ? '继续讨论' : stage === 'landscape' ? '继续全景' : '继续开题'
  return (
    <button
      type="button"
      data-stage={stage}
      className={`${variant === 'float' ? 'mo-pr-float-card' : 'mo-pr-grid-card'} is-stage-${stage}`}
      aria-label={`${continueHint}：${displayedTitle}（${stageZh}）`}
      title={displayedTitle}
      onClick={() => onOpen(p)}
    >
      {variant === 'float' ? <span className="m3-proposal-card-top" aria-hidden="true"><span className="m3-proposal-card-icon"><FileText size={20} /></span><ArrowUpRight className="m3-proposal-card-arrow" size={18} /></span> : null}
      <strong className="mo-pr-card-title">{displayedTitle}</strong>
      <span className="mo-pr-card-meta">
        <span className={`mo-pr-tag is-stage-${stage}`}>{stageZh}</span>
        <time dateTime={String(p.updated_at)}>{relativeTime(p.updated_at)}</time>
      </span>
      {variant !== 'float' ? <span className="mo-pr-card-go" aria-hidden="true">{continueHint}<ArrowRight /></span> : null}
    </button>
  )
}
