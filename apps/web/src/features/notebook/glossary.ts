import type { GlossaryItem } from '@/types/notebook'

import type { ChunkIndex, ChunkRef } from './useChunkIndex'

export type Mastery = 'known' | 'again'

export interface ParsedGlossary {
  /** Markdown before the table (coverage sentence). */
  intro: string
  items: GlossaryItem[]
  /** Markdown after the table (概念之间的关系). */
  rest: string
}

const REF = /\[(S\d{1,3}(?:\.\d{1,3})?)\]/g
const COLUMNS: Record<keyof Omit<GlossaryItem, 'id'>, string[]> = {
  term: ['术语', '概念', '名称', 'term'],
  category: ['类别', '类型', '分类', 'category'],
  explanation: ['解释', '含义', '说明', '定义', 'explanation'],
  location: ['位置', 'location'],
  refs: ['出处', '引用', '来源', 'refs'],
}

function cells(line: string): string[] {
  let body = line.trim()
  if (body.startsWith('|')) body = body.slice(1)
  if (body.endsWith('|') && !body.endsWith('\\|')) body = body.slice(0, -1)
  // Split on unescaped pipes; `a \|\| b` inside code stays one cell.
  return body.split(/(?<!\\)\|/).map((cell) => cell.trim().replace(/\\\|/g, '|'))
}

const isSeparator = (line: string) => {
  const parts = cells(line).filter(Boolean)
  return line.trim().startsWith('|') && parts.length > 0 && parts.every((part) => /^:?-{2,}:?$/.test(part.replace(/\s/g, '')))
}

const stripRefs = (text: string) => text.replace(REF, '').replace(/\s{2,}/g, ' ').trim()

/**
 * Split a glossary note into intro / table rows / the rest. Columns are matched by header
 * name so old 4-column outputs (no 类别) and new 5-column outputs both work.
 */
export function parseGlossaryMarkdown(content: string): ParsedGlossary {
  const lines = content.split('\n')
  let start = -1
  for (let i = 0; i < lines.length - 1; i += 1) {
    if (lines[i].trim().startsWith('|') && isSeparator(lines[i + 1])) {
      start = i
      break
    }
  }
  if (start < 0) return { intro: content, items: [], rest: '' }
  const header = cells(lines[start]).map((h) => h.replace(/[*`]/g, '').trim().toLowerCase())
  const column: Partial<Record<keyof typeof COLUMNS, number>> = {}
  for (const key of Object.keys(COLUMNS) as (keyof typeof COLUMNS)[]) {
    const pos = header.findIndex((name, index) => !Object.values(column).includes(index) && COLUMNS[key].some((n) => name.includes(n)))
    if (pos >= 0) column[key] = pos
  }
  if (column.term === undefined) Object.assign(column, { term: 0, explanation: 1, location: 2, refs: 3 })
  const items: GlossaryItem[] = []
  let end = start + 2
  for (; end < lines.length; end += 1) {
    const line = lines[end]
    if (!line.trim().startsWith('|')) break
    const row = cells(line)
    const cell = (key: keyof typeof COLUMNS) => {
      const pos = column[key]
      return pos !== undefined && pos < row.length ? row[pos] : ''
    }
    const term = stripRefs(cell('term'))
    if (!term) continue
    items.push({
      id: `g${items.length + 1}`,
      term,
      category: stripRefs(cell('category')).replace(/^[`*\s]+|[`*\s]+$/g, '') || null,
      explanation: stripRefs(cell('explanation')),
      location: stripRefs(cell('location')),
      refs: [...new Set([...line.matchAll(REF)].map((m) => m[1]))],
    })
  }
  return { intro: lines.slice(0, start).join('\n').trim(), items, rest: lines.slice(end).join('\n').trim() }
}

/** Structured items from the backend when present (new outputs), otherwise parsed from Markdown. */
export function glossaryOf(content: string, structured: GlossaryItem[] | undefined): ParsedGlossary {
  const parsed = parseGlossaryMarkdown(content)
  return structured?.length ? { ...parsed, items: structured } : parsed
}

const PATH = /[\w.-]+(?:\/[\w.-]+)*\.[A-Za-z]{1,5}\b/g

interface LineRange {
  start: number
  end: number
}

function lineRanges(text: string): LineRange[] {
  const out: LineRange[] = []
  for (const m of text.matchAll(/第\s*(\d+)\s*(?:[-–—~至到]\s*(\d+)\s*)?行/g)) out.push({ start: +m[1], end: +(m[2] ?? m[1]) })
  for (const m of text.matchAll(/:(\d+)(?:\s*[-–]\s*(\d+))?/g)) out.push({ start: +m[1], end: +(m[2] ?? m[1]) })
  return out
}

function score(chunk: ChunkRef, paths: string[], ranges: LineRange[]): number {
  const path = chunk.meta.path
  if (!path) return 0
  const pathHit = paths.some((p) => path === p || path.endsWith(`/${p}`) || p.endsWith(`/${path}`))
  if (!pathHit) return 0
  const start = chunk.meta.start_line ?? 0
  const end = chunk.meta.end_line ?? start
  const overlap = ranges.some((r) => start <= r.end && end >= r.start)
  return 2 + (overlap ? 2 : 0)
}

/**
 * The chunk that best matches the card's 「在代码中的位置」: a cited chunk in the same file
 * (overlapping lines first), else any chunk of that file and line range, else the first citation.
 */
export function locationRef(item: GlossaryItem, chunks: ChunkIndex): string | null {
  const paths = [...new Set(item.location.match(PATH) ?? [])]
  const ranges = lineRanges(item.location)
  let best: { ref: string; score: number } | null = null
  for (const ref of item.refs) {
    const chunk = chunks.byRef[ref]
    if (!chunk) continue
    const s = score(chunk, paths, ranges) + 1
    if (!best || s > best.score) best = { ref, score: s }
  }
  if (best && best.score >= 3) return best.ref
  if (paths.length && ranges.length) {
    for (const chunk of Object.values(chunks.byRef)) {
      if (score(chunk, paths, ranges) >= 4) return chunk.ref
    }
  }
  return best?.ref ?? null
}

export function shuffled<T>(list: T[], random: () => number = Math.random): T[] {
  const out = [...list]
  for (let i = out.length - 1; i > 0; i -= 1) {
    const j = Math.floor(random() * (i + 1))
    ;[out[i], out[j]] = [out[j], out[i]]
  }
  return out
}

/**
 * Normalized concept key: `addPoint()`, addPoint and ' AddPoint ' are one concept.
 * Mirror of concept_key() in apps/api/mo_api/services/notebook_mastery.py; keep them in sync.
 */
export function conceptKey(term: string): string {
  return term
    .normalize('NFKC')
    .replace(/`/g, '')
    .replace(/\(\s*\)/g, '')
    .replace(/\s*[/／、,，;；|]\s*/g, ' / ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/^[。.：:]+|[。.：:]+$/g, '')
    .trim()
    .toLowerCase()
    .slice(0, 200)
}

/** One-shot request (e.g. from the guided-learning summary) to open a glossary deck straight in 只看再看看 mode. */
export const glossaryReviewRequest: { noteId: string | null } = { noteId: null }
