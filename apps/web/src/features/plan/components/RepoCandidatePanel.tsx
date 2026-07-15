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
        <h2 id="candidate-title" className="text-base font-semibold">候选仓库</h2>
        <p className="text-sm text-[var(--mo-ink-muted)]">选择 1–5 个仓库并明确写回任务。</p>
      </div>
      {discoveryNote && <p className="border-l-2 border-blue-600 pl-3 text-sm">{discoveryNote}</p>}
      <div className="max-h-[30rem] space-y-2 overflow-y-auto pr-1">
        {candidates.map((candidate) => {
          const checked = selectedRepoUrls.includes(candidate.repo_url)
          return (
            <label
              key={candidate.repo_url}
              className={cn(
                'flex gap-3 border border-[var(--mo-line)] bg-background/70 p-3',
                checked && 'border-blue-500 bg-blue-50/60',
              )}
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
                  className="break-all font-medium text-blue-700 hover:underline"
                >
                  {candidate.repo_name}
                </a>
                <span className="mt-1 block text-xs text-[var(--mo-ink-muted)]">
                  {candidate.description ?? '描述待补充'} · {candidate.stars} stars
                </span>
                <span className="mt-1 block text-xs text-[var(--mo-ink-muted)]">
                  {candidate.relevance_reason || '相关性说明待补充'}
                </span>
              </span>
            </label>
          )
        })}
      </div>
      {!disabled && (
        <Button type="button" disabled={!selectionValid || pending} onClick={onConfirm}>
          确认调研仓库（{selectedRepoUrls.length}）
        </Button>
      )}
    </section>
  )
}
