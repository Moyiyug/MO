import { useMemo, useRef, useState, type MouseEvent } from 'react'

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
  /** 阅读优化：引用并到段尾、标识符只首次高亮；disclosure 折叠细节（见 SafeMarkdown）。默认开启。 */
  readable?: boolean | ReadableOptions
}

interface HoverState {
  ref: string
  top: number
  left: number
}

/** Markdown with [E##] ledger citations and [S#.#] notebook citations: hover previews, click opens the source. */
const NO_EVIDENCE: string[] = []

export function NotebookMarkdown({ content, evidenceIds = NO_EVIDENCE, chunks, onSourceRef, onEvidence, className, readable = true }: NotebookMarkdownProps) {
  const wrapper = useRef<HTMLDivElement>(null)
  const [hover, setHover] = useState<HoverState | null>(null)
  const prepared = useMemo(() => {
    const ledger = buildAgentCitationMap(content, evidenceIds)
    const sources = linkSourceCitations(ledger.markdown, { titleByPrefix: chunks.titleByPrefix })
    const markdown = markInferences(redactAgentMarkdown(sources.markdown, '内容包含无法安全展示的技术信息。'))
    const titles: Record<string, string> = { ...ledger.titles }
    for (const [href, ref] of Object.entries(sources.refByHref)) {
      const chunk = chunks.byRef[ref]
      const location = chunkLocation(chunk?.meta)
      titles[href] = `${ref} · ${chunk?.sourceTitle ?? sources.titles[href]}${location ? ` · ${location}` : ''}`
    }
    return { markdown, titles, evidenceByHref: ledger.evidenceByHref, refByHref: sources.refByHref }
  }, [content, evidenceIds, chunks])

  const onOver = (event: MouseEvent<HTMLDivElement>) => {
    const anchor = (event.target as HTMLElement).closest('.mo-cite a') as HTMLAnchorElement | null
    if (!anchor || !wrapper.current) return
    const href = anchor.getAttribute('href') ?? ''
    const ref = prepared.refByHref[href]
    if (!ref || !chunks.byRef[ref]) return
    const box = anchor.getBoundingClientRect()
    const host = wrapper.current.getBoundingClientRect()
    setHover({ ref, top: box.bottom - host.top + 6, left: Math.max(0, Math.min(box.left - host.left - 40, host.width - 340)) })
  }

  // Memoized so a hover re-render does not remount the citation anchors (which would swallow clicks).
  const body = useMemo(
    () => (
      <SafeMarkdown
        markdown={prepared.markdown}
        className={className}
        readable={readable}
        citationTitles={prepared.titles}
        onCitationClick={(href) => {
          const ref = prepared.refByHref[href]
          setHover(null)
          if (ref) {
            onSourceRef?.(ref)
            return
          }
          const evidenceId = prepared.evidenceByHref[href]
          if (evidenceId) onEvidence?.(evidenceId)
        }}
      />
    ),
    [prepared, className, readable, onSourceRef, onEvidence],
  )

  const chunk = hover ? chunks.byRef[hover.ref] : null
  const location = chunkLocation(chunk?.meta)
  return (
    <div
      ref={wrapper}
      className="mo-nb-md relative"
      onMouseOver={onOver}
      onMouseLeave={() => setHover(null)}
      onFocus={(event) => onOver(event as unknown as MouseEvent<HTMLDivElement>)}
    >
      {body}
      {hover && chunk ? (
        <div className="mo-cite-preview" style={{ top: hover.top, left: hover.left }} role="tooltip">
          <p className="mo-cite-preview-head">
            <span>{hover.ref}</span>
            {chunk.sourceTitle}
            {location ? <code>{location}</code> : null}
          </p>
          <pre>{chunk.text.length > 700 ? `${chunk.text.slice(0, 700)}…` : chunk.text}</pre>
          <p className="mo-cite-preview-foot">点击在左栏打开并定位</p>
        </div>
      ) : null}
    </div>
  )
}
