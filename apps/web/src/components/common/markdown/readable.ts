/**
 * Reading-oriented hast transforms for model output ("结论先行，细节按需"):
 *
 * - citeGroups: citation chips inside a paragraph / list item move to its end as one compact group.
 * - codeOnce:   an identifier is styled as inline code only on its first mention; repeats render plain.
 * - disclosure: keep the lead paragraph + up to 3 points visible; fold the rest behind 「展开详情」.
 *
 * They run after rehype-sanitize, so the classes and <details> they add are trusted markup.
 */

export interface HText {
  type: 'text'
  value: string
}
export interface HElement {
  type: 'element'
  tagName: string
  properties: Record<string, unknown>
  children: HNode[]
}
export type HNode = HElement | HText | { type: 'comment' | 'raw' | 'doctype'; value?: string }
export interface HRoot {
  type: 'root'
  children: HNode[]
}

export type DisclosureMode = 'answer' | 'document'

const BLOCK = new Set(['p', 'ul', 'ol', 'pre', 'table', 'blockquote', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'details', 'figure'])
const MAX_POINTS = 3

export const isElement = (node: HNode | undefined, tag?: string): node is HElement =>
  !!node && node.type === 'element' && (!tag || (node as HElement).tagName === tag)

const tagOf = (node: HNode | undefined) => (node && node.type === 'element' ? (node as HElement).tagName : '')

const isWhitespace = (node: HNode) => node.type === 'text' && !(node as HText).value.trim()

function isCite(node: HNode): node is HElement {
  return isElement(node, 'a') && String(node.properties?.href ?? '').startsWith('#cite-')
}

export function textOf(node: HNode): string {
  if (node.type === 'text') return (node as HText).value
  if (isElement(node)) return node.children.map(textOf).join('')
  return ''
}

function el(tagName: string, className: string | null, children: HNode[], properties: Record<string, unknown> = {}): HElement {
  return { type: 'element', tagName, properties: className ? { ...properties, className: [className] } : properties, children }
}

function classes(node: HElement): string[] {
  const value = node.properties?.className
  return Array.isArray(value) ? value.map(String) : typeof value === 'string' ? value.split(/\s+/) : []
}

function addClass(node: HElement, name: string) {
  node.properties = { ...node.properties, className: [...classes(node), name] }
}

/** Tidy the text left behind once chips are pulled out: no space before CJK punctuation, no doubled spaces. */
function tidyText(children: HNode[]): HNode[] {
  const merged: HNode[] = []
  for (const child of children) {
    const last = merged[merged.length - 1]
    if (child.type === 'text' && last?.type === 'text') (last as HText).value += (child as HText).value
    else merged.push(child.type === 'text' ? { ...(child as HText) } : child)
  }
  for (let i = 0; i < merged.length; i += 1) {
    const node = merged[i]
    if (node.type !== 'text') continue
    const text = node as HText
    text.value = text.value.replace(/[ \t]+(?=[，。；：！？、）)\],.;:!?])/g, '').replace(/[ \t]{2,}/g, ' ')
  }
  return merged
}

/** Move citation chips of one inline run to its end, deduplicated, wrapped in span.mo-cite-group. */
function groupRun(container: HElement) {
  const firstBlock = container.children.findIndex((child) => isElement(child) && BLOCK.has(child.tagName))
  const end = firstBlock === -1 ? container.children.length : firstBlock
  const inline = container.children.slice(0, end)
  const cites: HElement[] = []
  const seen = new Set<string>()
  const kept: HNode[] = []
  const SEP = /^[\s、，,;；]*$/
  inline.forEach((child, i) => {
    // separators between two chips ("[S1][S2]、[S3]") go away with the chips
    if (child.type === 'text' && SEP.test((child as HText).value) && i > 0 && isCite(inline[i - 1]) && inline[i + 1] && isCite(inline[i + 1])) return
    if (isCite(child)) {
      const href = String(child.properties.href)
      if (!seen.has(href)) {
        seen.add(href)
        cites.push(child)
      }
      return
    }
    kept.push(child)
  })
  if (!cites.length) return
  const tidy = tidyText(kept)
  const last = tidy[tidy.length - 1]
  if (last?.type === 'text') (last as HText).value = (last as HText).value.replace(/\s+$/, '')
  // AUDIT C2: show at most two chips; the rest fold behind a "···" chip and reveal on hover / keyboard focus
  const MAX_SHOWN = 2
  const shown: HNode[] = cites.map((cite, index) => {
    if (index < MAX_SHOWN || cites.length === MAX_SHOWN + 1) return cite
    addClass(cite, 'mo-cite-extra')
    return cite
  })
  if (cites.length > MAX_SHOWN + 1) shown.splice(MAX_SHOWN, 0, el('span', 'mo-cite-more', [{ type: 'text', value: '···' }], { ariaHidden: 'true', title: `另有 ${cites.length - MAX_SHOWN} 处引用` }))
  container.children = [...tidy, el('span', 'mo-cite-group', shown), ...container.children.slice(end)]
}

const isCiteLike = (node: HNode): boolean => isCite(node) || (isElement(node, 'span') && classes(node).includes('mo-cite-group'))
const INLINE_CODE_BLOCKS = new Set(['p', 'li', 'td', 'th', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote'])

/**
 * Keep citation chips glued to the text they cite: the last character before a run of chips
 * (usually 。or the last CJK char) and the chips go into one span.mo-cite-attach (white-space: nowrap),
 * so a chip can never wrap onto its own line.
 */
export function citeAttach(tree: HRoot | HElement) {
  const walk = (node: HRoot | HElement) => {
    const out: HNode[] = []
    const children = node.children
    let i = 0
    while (i < children.length) {
      const child = children[i]
      if (!isCiteLike(child)) {
        if (child.type === 'element' && tagOf(child) !== 'pre' && tagOf(child) !== 'code') walk(child as HElement)
        out.push(child)
        i += 1
        continue
      }
      // collect the run of chips (whitespace between chips is dropped)
      const run: HNode[] = []
      while (i < children.length && (isCiteLike(children[i]) || (isWhitespace(children[i]) && children[i + 1] && isCiteLike(children[i + 1])))) {
        if (isCiteLike(children[i])) run.push(children[i])
        i += 1
      }
      const prev = out[out.length - 1]
      if (prev?.type === 'text') {
        const text = prev as HText
        const trimmed = text.value.replace(/\s+$/, '')
        const chars = Array.from(trimmed)
        if (chars.length) {
          const last = chars.pop() as string
          text.value = chars.join('')
          if (!text.value) out.pop()
          out.push(el('span', 'mo-cite-attach', [{ type: 'text', value: last }, ...run]))
          continue
        }
      }
      if (prev && prev.type === 'element' && !BLOCK.has(tagOf(prev)) && !isCiteLike(prev)) {
        out.pop()
        out.push(el('span', 'mo-cite-attach', [prev, ...run]))
        continue
      }
      out.push(el('span', 'mo-cite-attach', run))
    }
    node.children = out
  }
  walk(tree)
}

export function citeGroups(tree: HRoot | HElement) {
  const walk = (node: HRoot | HElement) => {
    for (const child of node.children) {
      if (!isElement(child)) continue
      if (child.tagName === 'pre' || child.tagName === 'code') continue
      if (child.tagName === 'p' || child.tagName === 'li' || /^h[1-6]$/.test(child.tagName)) groupRun(child)
      walk(child)
    }
  }
  walk(tree)
}

/** Inline code: highlight an identifier on its first mention only. */
export function codeOnce(tree: HRoot | HElement) {
  const seen = new Set<string>()
  // AUDIT C2: at most one highlighted chip per paragraph / list item, so a sentence never turns into a row of grey boxes
  const walk = (node: HRoot | HElement, block: { used: boolean } | null) => {
    for (const child of node.children) {
      if (!isElement(child)) continue
      if (child.tagName === 'pre') continue
      if (child.tagName === 'code') {
        const key = textOf(child).trim()
        if (seen.has(key) || block?.used) addClass(child, 'mo-code-repeat')
        else {
          seen.add(key)
          if (block) block.used = true
          addClass(child, 'mo-icode')
        }
        continue
      }
      walk(child, INLINE_CODE_BLOCKS.has(child.tagName) ? { used: false } : block)
    }
  }
  walk(tree, null)
}

/** Mark block code so the renderer can tell it from inline code (unlabelled fences have no language class). */
export function markBlockCode(tree: HRoot | HElement) {
  const walk = (node: HRoot | HElement) => {
    for (const child of node.children) {
      if (!isElement(child)) continue
      if (child.tagName === 'pre') {
        for (const code of child.children) if (isElement(code, 'code')) addClass(code, 'mo-block-code')
        continue
      }
      walk(child)
    }
  }
  walk(tree)
}

interface Split {
  visible: HNode[]
  hidden: HNode[]
}

/** Split a run of blocks into lead (+ points) and the rest. `points` = how many list items may stay visible. */
function splitBlocks(blocks: HNode[], points: number, allowPoints: boolean): Split {
  const visible: HNode[] = []
  const hidden: HNode[] = []
  let index: number
  const items = blocks.filter((node) => !isWhitespace(node))
  const take = (node: HNode) => visible.push(node)
  const first = items[0]
  if (!first) return { visible, hidden }
  const takeList = (list: HElement) => {
    const lis = list.children.filter((child) => isElement(child, 'li'))
    if (lis.length <= points) {
      take(list)
      return
    }
    take({ ...list, children: lis.slice(0, points) })
    const rest: HElement = { ...list, properties: { ...list.properties }, children: lis.slice(points) }
    if (list.tagName === 'ol') rest.properties.start = Number(list.properties.start ?? 1) + points
    hidden.push(rest)
  }
  if (tagOf(first) === 'p') {
    take(first)
    index = 1
    const second = items[1]
    if (allowPoints && second && isElement(second) && (second.tagName === 'ul' || second.tagName === 'ol')) {
      takeList(second)
      index = 2
    } else if (allowPoints && second && isElement(second, 'table')) {
      take(second)
      index = 2
    }
  } else if (tagOf(first) === 'ul' || tagOf(first) === 'ol') {
    takeList(first as HElement)
    index = 1
  } else {
    take(first)
    index = 1
  }
  hidden.push(...items.slice(index))
  return { visible, hidden }
}

function worthFolding(hidden: HNode[]): boolean {
  if (!hidden.length) return false
  const heavy = hidden.some((node) => isElement(node) && ['pre', 'table', 'ul', 'ol', 'blockquote', 'h2', 'h3', 'h4'].includes(node.tagName))
  return heavy || hidden.map(textOf).join('').trim().length > 90
}

function details(hidden: HNode[], label = '展开详情'): HElement {
  return el('details', 'mo-more', [el('summary', null, [{ type: 'text', value: label }]), el('div', 'mo-more-body', hidden)])
}

const headingLevel = (node: HNode) => (isElement(node) && /^h[1-6]$/.test(node.tagName) ? Number(node.tagName[1]) : 0)

export function disclosure(tree: HRoot, mode: DisclosureMode) {
  const nodes = tree.children
  if (mode === 'answer') {
    // One fold for the whole answer: lead + up to 3 points stay, everything else (incl. later sections) folds.
    let start = 0
    const lead: HNode[] = []
    while (start < nodes.length && (isWhitespace(nodes[start]) || headingLevel(nodes[start]))) {
      if (headingLevel(nodes[start])) lead.push(nodes[start])
      start += 1
    }
    const firstHeading = nodes.findIndex((node, i) => i >= start && headingLevel(node) > 0)
    const sectionEnd = firstHeading === -1 ? nodes.length : firstHeading
    const { visible, hidden } = splitBlocks(nodes.slice(start, sectionEnd), MAX_POINTS, true)
    const rest = [...hidden, ...nodes.slice(sectionEnd).filter((node) => !isWhitespace(node))]
    const leadPara = visible.find((node) => isElement(node, 'p'))
    if (leadPara && isElement(leadPara)) addClass(leadPara, 'mo-lead')
    if (!worthFolding(rest)) {
      return
    }
    tree.children = [...lead, ...visible, details(rest)]
    return
  }
  // Document: fold per section. h2 (and the preamble) keep lead + 3 points; h3+ keep only their lead.
  const out: HNode[] = []
  let i = 0
  const flush = (level: number, blocks: HNode[]) => {
    const { visible, hidden } = splitBlocks(blocks, level >= 3 ? 1 : MAX_POINTS, level < 3)
    const leadPara = visible.find((node) => isElement(node, 'p'))
    if (leadPara && isElement(leadPara) && level < 3) addClass(leadPara, 'mo-lead')
    if (worthFolding(hidden)) out.push(...visible, details(hidden))
    else out.push(...visible, ...hidden)
  }
  let level = 0
  let section: HNode[] = []
  while (i < nodes.length) {
    const node = nodes[i]
    const h = headingLevel(node)
    if (h && h <= 3) {
      flush(level, section)
      out.push(node)
      level = h
      section = []
    } else {
      section.push(node)
    }
    i += 1
  }
  flush(level, section)
  tree.children = out
}

export interface ReadableOptions {
  disclosure?: DisclosureMode
}

/** rehype plugin (use after rehype-sanitize). */
export function rehypeReadable(options: ReadableOptions = {}) {
  return (tree: HRoot) => {
    markBlockCode(tree)
    citeGroups(tree)
    codeOnce(tree)
    citeAttach(tree)
    if (options.disclosure) disclosure(tree, options.disclosure)
  }
}

/** rehype plugin for plain (non-readable) markdown: only glue citation chips to their text. */
export function rehypeCiteAttach() {
  return (tree: HRoot) => citeAttach(tree)
}
