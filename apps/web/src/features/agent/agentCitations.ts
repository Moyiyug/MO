import { el, isElement, type HElement, type HNode, type HRoot, type HText } from '@/components/common/markdown/readable'

/** Notebook chunks travel in evidence_ids but are cited as [S#.#], not [E##]. */
export function ledgerEvidenceIds(evidenceIds: string[]): string[] {
  return evidenceIds.filter((id) => !id.startsWith('nbchunk:'))
}

const CITATION_OR_CLAIM = /\[((?:S\d{1,3}(?:\.\d{1,3})?\s*[,，、;；]\s*)+S\d{1,3}(?:\.\d{1,3})?|S\d{1,3}(?:\.\d{1,3})?|E\d{1,3})\]|「推断」|（待核实）/g
const SOURCE_SEPARATOR = /[,，、;；]/

export interface SourceCitationInfo {
  titleByPrefix: Record<string, string>
  deletedByPrefix?: Record<string, string>
  pageByRef?: Record<string, number>
}

const text = (value: string): HText => ({ type: 'text', value })
const citation = (href: string, label: string) => el('a', null, [text(label)], { href })

/** Decorate prose in the sanitized tree. The Markdown parser has already separated code and links. */
export function agentCitations(evidenceIds: string[], sources?: SourceCitationInfo) {
  const ledger = ledgerEvidenceIds(evidenceIds).map((evidenceId, index) => ({
    evidenceId,
    href: `#cite-agent-${index + 1}`,
    label: String(index + 1),
  }))
  const titles = Object.fromEntries(ledger.map(({ href, label }) => [href, `证据 ${label}`]))
  const evidenceByHref = Object.fromEntries(ledger.map(({ href, evidenceId }) => [href, evidenceId]))

  function renderReference(ref: string): HNode {
    if (ref.startsWith('E')) {
      const item = ledger[Number(ref.slice(1)) - 1]
      return item ? citation(item.href, item.label) : text(`[${ref}]`)
    }
    const prefix = ref.split('.')[0]
    if (sources?.titleByPrefix[prefix]) {
      const page = sources.pageByRef?.[ref]
      return citation(`#cite-src-${ref}`, page ? `${ref}·p${page}` : ref)
    }
    return text(sources?.deletedByPrefix?.[prefix] !== undefined
      ? `〔${ref} · 来源已删除〕`
      : `[${ref}]`)
  }

  function decorate(tree: HRoot) {
    let hasReference = false
    const walk = (node: HRoot | HElement, emphasized = false) => {
      node.children = node.children.flatMap((child) => {
        if (isElement(child) && !['pre', 'code', 'a'].includes(child.tagName)) {
          walk(child, emphasized || child.tagName === 'strong')
        }
        if (isElement(child, 'a') && String(child.properties.href ?? '').startsWith('#cite-')) hasReference = true
        if (child.type !== 'text') return [child]
        const out: HNode[] = []
        let start = 0
        for (const match of child.value.matchAll(CITATION_OR_CLAIM)) {
          if (match.index > start) out.push(text(child.value.slice(start, match.index)))
          const [literal, refs] = match
          if (refs) {
            hasReference = true
            out.push(...refs.split(SOURCE_SEPARATOR).map((ref) => renderReference(ref.trim())))
          } else {
            out.push(emphasized ? text(literal) : el('strong', null, [text(literal)]))
          }
          start = match.index + literal.length
        }
        if (!start) return [child]
        if (start < child.value.length) out.push(text(child.value.slice(start)))
        return out
      })
    }
    walk(tree)
    if (ledger.length && !hasReference) {
      const strip = ledger.flatMap(({ href, label }, index) => [text(index ? ' ' : '依据：'), citation(href, label)])
      tree.children.push(el('p', null, strip))
    }
  }

  return { decorate, titles, evidenceByHref }
}
