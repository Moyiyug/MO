import type { ReportEvidenceIndexItem, ReportSectionV3 } from '@/types'

export interface SectionCitation {
  ref: string
  number: number
  evidenceId: string
  anchor: string
  evidence?: ReportEvidenceIndexItem
}

const REF_PATTERN = /\[E(\d{1,3})\]/g
const EVIDENCE_LINK_LINE = /^\s*\[查看\s*\d+\s*条依据\]\([^)]*\)\s*$/gm

/** 章节内引用：只保留正文里真正出现、且能对上本章证据包的编号。 */
export function sectionCitations(
  section: ReportSectionV3,
  evidenceById: Map<string, ReportEvidenceIndexItem>,
): SectionCitation[] {
  const byRef = new Map((section.cited_evidence ?? []).map((row) => [row.ref, row.evidence_id]))
  const used: SectionCitation[] = []
  const seen = new Set<string>()
  for (const match of section.markdown.matchAll(REF_PATTERN)) {
    const ref = `E${match[1].padStart(2, '0')}`
    const evidenceId = byRef.get(ref)
    if (!evidenceId || seen.has(ref)) continue
    seen.add(ref)
    used.push({
      ref,
      number: used.length + 1,
      evidenceId,
      anchor: `cite-${section.key}-${ref}`,
      evidence: evidenceById.get(evidenceId),
    })
  }
  return used
}

/** 把 [E03] 换成上标数字链接；对不上的编号直接去掉；去掉旧的“查看 N 条依据”行。 */
export function markdownWithCitations(markdown: string, citations: SectionCitation[]): string {
  const byRef = new Map(citations.map((item) => [item.ref, item]))
  return markdown
    .replace(EVIDENCE_LINK_LINE, '')
    .replace(REF_PATTERN, (_whole, digits: string) => {
      const item = byRef.get(`E${digits.padStart(2, '0')}`)
      return item ? `[${item.number}](#${item.anchor})` : ''
    })
}

export function citationTitles(citations: SectionCitation[]): Record<string, string> {
  return Object.fromEntries(
    citations.map((item) => [
      `#${item.anchor}`,
      item.evidence ? `${item.evidence.source_title}：${item.evidence.excerpt.slice(0, 120)}` : `证据 ${item.number}`,
    ]),
  )
}
