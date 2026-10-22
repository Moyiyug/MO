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

/** Notebook source chunks travel in evidence_ids with this prefix; they are cited as [S#.#], not [E##]. */
export const NOTEBOOK_CHUNK_PREFIX = 'nbchunk:'

export function ledgerEvidenceIds(evidenceIds: string[]): string[] {
  return evidenceIds.filter((id) => !id.startsWith(NOTEBOOK_CHUNK_PREFIX))
}

const SOURCE_LIST = /\[((?:S\d{1,3}(?:\.\d{1,3})?\s*[,，、;；]\s*)+S\d{1,3}(?:\.\d{1,3})?)\]/g
const SOURCE_REF = /\[(S\d{1,3}(?:\.\d{1,3})?)\](?!\()/g

export interface SourceCitationInfo {
  /** "S2" → title */
  titleByPrefix: Record<string, string>
  /** "S3" → title of a deleted source (its number is never reused, P1-2) */
  deletedByPrefix?: Record<string, string>
  /** "S3.12" → PDF page of a paper chunk; the chip reads 「S3.12·p5」 */
  pageByRef?: Record<string, number>
}

export const DELETED_SOURCE_LABEL = '来源已删除'


/** Turn [S2.3] (and lists like [S1.2, S2.1]) into clickable #cite-src- links. */
export function linkSourceCitations(
  markdown: string,
  info: SourceCitationInfo,
): { markdown: string; titles: Record<string, string>; refByHref: Record<string, string> } {
  const titles: Record<string, string> = {}
  const refByHref: Record<string, string> = {}
  const expanded = markdown.replace(SOURCE_LIST, (_whole, inner: string) =>
    inner
      .split(/[,，、;；]/)
      .map((part) => `[${part.trim()}]`)
      .join(''),
  )
  const linked = expanded.replace(SOURCE_REF, (whole, ref: string) => {
    const prefix = ref.split('.')[0]
    const title = info.titleByPrefix[prefix]
    if (!title) {
      const gone = info.deletedByPrefix?.[prefix]
      return gone !== undefined ? `〔${ref} · ${DELETED_SOURCE_LABEL}〕` : whole
    }
    const href = `#cite-src-${ref}`
    titles[href] = `来源 ${ref} · ${title}`
    refByHref[href] = ref
    const page = info.pageByRef?.[ref]
    return `[${page ? `${ref}·p${page}` : ref}](${href})`
  })
  return { markdown: linked, titles, refByHref }
}

export function buildAgentCitationMap(
  content: string,
  evidenceIds: string[],
): AgentCitationMap {
  const ordered = ledgerEvidenceIds(evidenceIds)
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
  if (ordered.length > 0 && used.size === 0 && !/\[E\d{1,3}\]/.test(content) && !/\[S\d/.test(content)) {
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

/** Highlight 「推断」 and 「（待核实）」 so unsupported claims stay visible (P1-1). */
export const PENDING_CLAIM_MARK = '（待核实）'

export function markInferences(markdown: string): string {
  return markdown
    .replaceAll('「推断」', '**「推断」**')
    .replaceAll(`**${PENDING_CLAIM_MARK}**`, PENDING_CLAIM_MARK)
    .replaceAll(PENDING_CLAIM_MARK, `**${PENDING_CLAIM_MARK}**`)
}
