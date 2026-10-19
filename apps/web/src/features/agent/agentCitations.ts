/** Map assistant evidence_ids to clickable [E01]-style citations. */

const REF_PATTERN = /\[E(\d{1,3})\]/g

export interface AgentCitationMap {
  /** markdown ready for SafeMarkdown, with #cite-agent-N links */
  markdown: string
  /** href -> title */
  titles: Record<string, string>
  /** href -> evidenceId */
  evidenceByHref: Record<string, string>
}

export function buildAgentCitationMap(
  content: string,
  evidenceIds: string[],
): AgentCitationMap {
  const ordered = [...evidenceIds]
  const byRef = new Map<string, { evidenceId: string; number: number; href: string }>()
  ordered.forEach((evidenceId, index) => {
    const number = index + 1
    const ref = `E${String(number).padStart(2, '0')}`
    const href = `#cite-agent-${number}`
    byRef.set(ref, { evidenceId, number, href })
  })

  let markdown = content
  const used = new Set<string>()
  markdown = markdown.replace(REF_PATTERN, (_whole, digits: string) => {
    const ref = `E${digits.padStart(2, '0')}`
    const item = byRef.get(ref)
    if (!item) return _whole
    used.add(ref)
    return `[${item.number}](${item.href})`
  })

  // If the model only returned evidence_ids without [E##] in text, append a cite strip.
  if (ordered.length > 0 && used.size === 0 && !REF_PATTERN.test(content)) {
    const strip = ordered
      .map((_, index) => {
        const number = index + 1
        return `[${number}](#cite-agent-${number})`
      })
      .join(' ')
    markdown = `${markdown.trimEnd()}\n\n依据：${strip}`
  }

  const titles: Record<string, string> = {}
  const evidenceByHref: Record<string, string> = {}
  for (const item of byRef.values()) {
    titles[item.href] = `证据 ${item.number}`
    evidenceByHref[item.href] = item.evidenceId
  }
  return { markdown, titles, evidenceByHref }
}

/** Highlight 「推断」 so unsupported claims stay visible. */
export function markInferences(markdown: string): string {
  return markdown.replaceAll('「推断」', '**「推断」**')
}
