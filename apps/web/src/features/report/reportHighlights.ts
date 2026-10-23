import type { ReportSnapshot } from '@/types'

const LIST_ITEM = /^(?:[-*]|\d+\.)\s+(.+)$/

function truncate(text: string): string {
  const flat = text.replace(/\s+/g, ' ').trim()
  if (flat.length <= 80) return flat
  return `${flat.slice(0, 80)}…`
}

export function reportHighlights(snapshot: Pick<ReportSnapshot, 'sections'>, max = 3): string[] {
  const section = snapshot.sections.find((item) => item.key === 'conclusion')
  if (!section?.markdown.trim()) return []

  const lines = section.markdown.split('\n')
  let start = 0
  while (start < lines.length && (lines[start].trim() === '' || /^##\s+/.test(lines[start].trim()))) start += 1

  const cleaned = lines
    .slice(start)
    .join('\n')
    .replace(/\[E\d+\]/g, '')
    .replace(/\*\*/g, '')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/\\([\\`*_{}[\]()#+\-.!|])/g, '$1')

  const listItems = cleaned
    .split('\n')
    .map((line) => LIST_ITEM.exec(line.trim()))
    .flatMap((match) => (match?.[1].trim() ? [match[1].trim()] : []))

  const pieces = listItems.length > 0
    ? listItems
    : cleaned.split(/[。！？!?]+|\.(?!\d)/).map((sentence) => sentence.trim()).filter(Boolean)

  return pieces.slice(0, max).map(truncate)
}
