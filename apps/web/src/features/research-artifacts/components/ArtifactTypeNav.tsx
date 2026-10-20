import { AlertTriangle, CheckCircle2 } from 'lucide-react'

import type { ArtifactSummary, ArtifactType } from '@/types'

import { ARTIFACT_PRESENTATIONS } from '../artifactPresentation'

interface ArtifactTypeNavProps {
  summaries: ArtifactSummary[]
  selectedType: ArtifactType
  onSelect: (artifactType: ArtifactType) => void
}

export function ArtifactTypeNav({ summaries, selectedType, onSelect }: ArtifactTypeNavProps) {
  return (
    <nav aria-label="研究产物索引" className="mo-artifact-index m3-art-index">
      <ol>
        {summaries.map((summary) => {
          const presentation = ARTIFACT_PRESENTATIONS[summary.artifact_type]
          const selected = summary.artifact_type === selectedType
          const hasConcern = summary.blocker_count > 0 || summary.evidence_coverage.missing_count > 0
          return (
            <li key={summary.artifact_type}>
              <button
                type="button"
                aria-current={selected ? 'page' : undefined}
                onClick={() => onSelect(summary.artifact_type)}
                className="m3-art-index-item"
              >
                <span className="m3-art-code">
                  {presentation.code}
                </span>
                <span className="min-w-0">
                  <span className="block font-medium">{presentation.label}</span>
                  <span className="m3-li-sub block">
                    版本 {summary.version} · 证据 {summary.evidence_coverage.resolved_count}/{summary.evidence_coverage.referenced_count}
                  </span>
                </span>
                {hasConcern ? (
                  <AlertTriangle className="h-4 w-4 text-[var(--m3-st-wait-o)]" aria-label="有待处理项" />
                ) : (
                  <CheckCircle2 className="h-4 w-4 text-[var(--m3-st-ok-o)]" aria-label="无阻断项" />
                )}
              </button>
            </li>
          )
        })}
      </ol>
    </nav>
  )
}
