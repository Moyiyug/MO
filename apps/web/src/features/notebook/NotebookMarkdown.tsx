import { useMemo } from 'react'

import { SafeMarkdown } from '@/components/common/SafeMarkdown'
import type { ReadableOptions } from '@/components/common/markdown/readable'
import { agentCitations } from '@/features/agent/agentCitations'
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
    const citations = agentCitations(evidenceIds, chunks)
    const titles = { ...citations.titles }
    for (const [ref, title] of Object.entries(chunks.titleByPrefix)) {
      titles[`#cite-src-${ref}`] = `${ref} · ${title}`
    }
    for (const chunk of Object.values(chunks.byRef)) {
      const location = chunkLocation(chunk.meta)
      titles[`#cite-src-${chunk.ref}`] = `${chunk.ref} · ${chunk.sourceTitle}${location ? ` · ${location}` : ''}`
    }
    return { ...citations, titles }
  }, [evidenceIds, chunks])

  return (
    <div className="mo-nb-md">
      <SafeMarkdown
        markdown={redactAgentMarkdown(content, '内容包含无法安全展示的技术信息。')}
        className={className}
        readable={readable}
        citationTitles={prepared.titles}
        citationsPending={pending}
        decorate={prepared.decorate}
        onCitationClick={(href) => {
          const ref = /^#cite-src-(S\d{1,3}(?:\.\d{1,3})?)$/.exec(href)?.[1]
          if (ref && chunks.titleByPrefix[ref.split('.')[0]]) {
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
