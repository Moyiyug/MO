import { AlertTriangle, CheckCircle2 } from 'lucide-react'

import { cn } from '@/lib/utils'
import type { ArtifactSummary, ArtifactType } from '@/types'

import { ARTIFACT_PRESENTATIONS } from '../artifactPresentation'

interface ArtifactTypeNavProps {
  summaries: ArtifactSummary[]
  selectedType: ArtifactType
  onSelect: (artifactType: ArtifactType) => void
}

export function ArtifactTypeNav({ summaries, selectedType, onSelect }: ArtifactTypeNavProps) {
  return (
    <nav aria-label="研究产物索引" className="mo-artifact-index border-y border-[var(--mo-line)]">
      <ol>
        {summaries.map((summary) => {
          const presentation = ARTIFACT_PRESENTATIONS[summary.artifact_type]
          const selected = summary.artifact_type === selectedType
          const hasConcern = summary.blocker_count > 0 || summary.evidence_coverage.missing_count > 0
          return (
            <li key={summary.artifact_type} className="border-b border-[var(--mo-line)] last:border-b-0">
              <button
                type="button"
                aria-current={selected ? 'page' : undefined}
                onClick={() => onSelect(summary.artifact_type)}
                className={cn(
                  'grid w-full grid-cols-[3rem_minmax(0,1fr)_auto] items-start gap-3 px-3 py-4 text-left transition-colors',
                  selected
                    ? 'bg-blue-700 text-white'
                    : 'bg-background/60 hover:bg-blue-50/70 hover:text-blue-950',
                )}
              >
                <span className={cn('font-mono text-xs', selected ? 'text-blue-100' : 'text-blue-700')}>
                  {presentation.code}
                </span>
                <span className="min-w-0">
                  <span className="block font-medium">{presentation.label}</span>
                  <span className={cn('mt-1 block text-xs', selected ? 'text-blue-100' : 'text-[var(--mo-ink-muted)]')}>
                    版本 {summary.version} · 证据 {summary.evidence_coverage.resolved_count}/{summary.evidence_coverage.referenced_count}
                  </span>
                </span>
                {hasConcern ? (
                  <AlertTriangle className={cn('h-4 w-4', selected ? 'text-amber-200' : 'text-amber-700')} aria-label="有待处理项" />
                ) : (
                  <CheckCircle2 className={cn('h-4 w-4', selected ? 'text-emerald-200' : 'text-emerald-700')} aria-label="无阻断项" />
                )}
              </button>
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
