import type { MapNode } from '@/types/proposal'

/** Layered top→bottom layout: a node's row is its longest prerequisite chain (fits the tall dialog canvas). */
export function layoutKnowledgeMap(nodes: MapNode[], colGap = 250, rowGap = 104) {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const depth = new Map<string, number>()
  const visit = (id: string, seen: Set<string>): number => {
    if (depth.has(id)) return depth.get(id)!
    if (seen.has(id)) return 0
    seen.add(id)
    const node = byId.get(id)
    const d = node && node.prereqs.length ? 1 + Math.max(...node.prereqs.filter((p) => byId.has(p)).map((p) => visit(p, seen)), -1) : 0
    depth.set(id, d)
    return d
  }
  nodes.forEach((n) => visit(n.id, new Set()))
  const columns = new Map<number, MapNode[]>()
  nodes.forEach((n) => {
    const d = depth.get(n.id) ?? 0
    columns.set(d, [...(columns.get(d) ?? []), n])
  })
  const tallest = Math.max(1, ...[...columns.values()].map((c) => c.length))
  const pos: Record<string, { x: number; y: number }> = {}
  columns.forEach((col, d) => {
    const offset = ((tallest - col.length) * colGap) / 2
    col.forEach((n, i) => { pos[n.id] = { x: offset + i * colGap, y: d * rowGap } })
  })
  return pos
}

export const MASTERY_TEXT: Record<MapNode['status'], string> = { untested: '未检查', mastered: '已掌握', gap: '需补背景' }

/** Text sent to the notebook Agent when the user asks for an explanation of a wrong answer. */
export function explainRequest(node: MapNode, yourAnswer: string | null, correctAnswer: string) {
  return [
    `请讲解知识点「${node.label}」。我在开题知识地图的检查题里答错了：`,
    `题目：${node.question.stem}`,
    `选项：${node.question.options.map((o, i) => `${String.fromCharCode(65 + i)}. ${o}`).join('；')}`,
    `我的答案：${yourAnswer ?? '不知道'}`,
    `正确答案：${correctAnswer}`,
    '请说明我可能误解了什么、正确答案为什么对，再用一个小例子帮我理解。',
  ].join('\n')
}
