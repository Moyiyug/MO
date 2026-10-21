import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { RepoCandidate } from '@/types'

interface RepoCandidatePanelProps {
  candidates: RepoCandidate[]
  selectedRepoUrls: string[]
  discoveryNote: string | null
  disabled: boolean
  pending: boolean
  onToggle: (repoUrl: string) => void
  onConfirm: () => void
}

export function RepoCandidatePanel({
  candidates,
  selectedRepoUrls,
  discoveryNote,
  disabled,
  pending,
  onToggle,
  onConfirm,
}: RepoCandidatePanelProps) {
  const selectionValid = selectedRepoUrls.length >= 1 && selectedRepoUrls.length <= 5
  return (
    <section className="space-y-3" aria-labelledby="candidate-title">
      <div>
        <h2 id="candidate-title" className="m3-cand-title">候选仓库</h2>
        <p className="m3-cand-help">选择 1–5 个仓库并明确写回任务。</p>
      </div>
      {discoveryNote && <p className="m3-cand-note">{discoveryNote}</p>}
      <div className="m3-cand-list">
        {candidates.map((candidate) => {
          const checked = selectedRepoUrls.includes(candidate.repo_url)
          return (
            <label
              key={candidate.repo_url}
              className={cn('m3-cand', checked && 'is-checked')}
            >
              <input
                type="checkbox"
                checked={checked}
                disabled={disabled || pending}
                onChange={() => onToggle(candidate.repo_url)}
              />
              <span className="min-w-0">
                <a
                  href={candidate.repo_url}
                  target="_blank"
                  rel="noreferrer"
                  className="m3-cand-name"
                >
                  {candidate.repo_name}
                </a>
                <span className="m3-badge m3-cand-stars">★ {formatStars(candidate.stars)}</span>
                <span className="m3-cand-desc">
                  {candidate.description ?? '描述待补充'}
                </span>
                <span className="m3-cand-desc">
                  {candidate.relevance_reason || '相关性说明待补充'}
                </span>
              </span>
            </label>
          )
        })}
      </div>
      {!disabled && (
        <Button type="button" variant="tint" disabled={!selectionValid || pending} onClick={onConfirm}>
          确认调研仓库（{selectedRepoUrls.length}）
        </Button>
      )}
    </section>
  )
}

function formatStars(stars: number): string {
  if (!Number.isFinite(stars)) return '—'
  return stars >= 1000 ? `${(stars / 1000).toFixed(stars >= 10_000 ? 0 : 1)}k` : String(stars)
}
