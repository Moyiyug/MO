import { useMemo } from 'react'

import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import type { ReadableOptions } from '@/components/common/markdown/readable'
import { buildAgentCitationMap, linkSourceCitations, markInferences } from '@/features/agent/agentCitations'
import { redactAgentMarkdown } from '@/features/agent/toolPresentation'

import { chunkLocation, type ChunkIndex } from './useChunkIndex'

export interface NotebookMarkdownProps {
  content: string
  evidenceIds?: string[]
  chunks: ChunkIndex
  onSourceRef?: (ref: string) => void
  onEvidence?: (evidenceId: string) => void
  className?: string
  pending?: boolean
  /** 阅读优化：相邻引用就地成组、标识符只首次高亮；disclosure 折叠细节（见 SafeMarkdown）。默认开启。 */
  readable?: boolean | ReadableOptions
}

/** Markdown with [E##] ledger citations and [S#.#] notebook citations. Click opens the source. */
const NO_EVIDENCE: string[] = []

export function NotebookMarkdown({ content, evidenceIds = NO_EVIDENCE, chunks, onSourceRef, onEvidence, className, readable = true, pending = false }: NotebookMarkdownProps) {
  const prepared = useMemo(() => {
    const ledger = buildAgentCitationMap(content, evidenceIds)
    const sources = linkSourceCitations(ledger.markdown, { titleByPrefix: chunks.titleByPrefix, deletedByPrefix: chunks.deletedByPrefix, pageByRef: chunks.pageByRef })
    const markdown = markInferences(redactAgentMarkdown(sources.markdown, '内容包含无法安全展示的技术信息。'))
    const titles: Record<string, string> = { ...ledger.titles }
    for (const [href, ref] of Object.entries(sources.refByHref)) {
      const chunk = chunks.byRef[ref]
      const location = chunkLocation(chunk?.meta)
      titles[href] = `${ref} · ${chunk?.sourceTitle ?? sources.titles[href]}${location ? ` · ${location}` : ''}`
    }
    return { markdown, titles, evidenceByHref: ledger.evidenceByHref, refByHref: sources.refByHref }
  }, [content, evidenceIds, chunks])

  return (
    <div className="mo-nb-md">
      <SafeMarkdown
        markdown={prepared.markdown}
        className={className}
        readable={readable}
        citationTitles={prepared.titles}
        citationsPending={pending}
        onCitationClick={(href) => {
          const ref = prepared.refByHref[href]
          if (ref) {
            onSourceRef?.(ref)
            return
          }
          const evidenceId = prepared.evidenceByHref[href]
          if (evidenceId) onEvidence?.(evidenceId)
        }}
      />
    </div>
  )
}
