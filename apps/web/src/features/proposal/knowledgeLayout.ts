import type { MapEdge, MapEdgeKind, MapNode } from '@/types/proposal'

/** Collect edges from explicit map.edges or node adjacency lists (multi-parent DAG + related/parallel). */
export function collectMapEdges(nodes: MapNode[], explicit?: MapEdge[]): MapEdge[] {
  if (explicit?.length) return explicit
  const edges: MapEdge[] = []
  const seen = new Set<string>()
  const push = (source: string, target: string, kind: MapEdgeKind) => {
    const a = kind === 'prereq' ? source : [source, target].sort()[0]
    const b = kind === 'prereq' ? target : [source, target].sort()[1]
    const id = `e-${a}-${b}-${kind}`
    if (seen.has(id)) return
    seen.add(id)
    edges.push({ id, source: a, target: b, kind })
  }
  for (const n of nodes) {
    for (const p of n.prereqs || []) push(p, n.id, 'prereq')
    for (const p of n.related || []) push(p, n.id, 'related')
    for (const p of n.parallel || []) push(p, n.id, 'parallel')
  }
  return edges
}

/**
 * Layered top→bottom DAG layout with optional theme-cluster swimlanes (x-offset by cluster).
 * Supports multi-parent prerequisites (longest-path depth); related/parallel do not affect depth.
 */
export function layoutKnowledgeMap(nodes: MapNode[], colGap = 220, rowGap = 110) {
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const depth = new Map<string, number>()
  const visit = (id: string, seen: Set<string>): number => {
    if (depth.has(id)) return depth.get(id)!
    if (seen.has(id)) return 0
    seen.add(id)
    const node = byId.get(id)
    const parents = (node?.prereqs || []).filter((p) => byId.has(p))
    const d = parents.length ? 1 + Math.max(...parents.map((p) => visit(p, seen)), -1) : 0
    depth.set(id, d)
    return d
  }
  nodes.forEach((n) => visit(n.id, new Set()))

  const clusters = [...new Set(nodes.map((n) => n.cluster || '').filter(Boolean))]
  const clusterIndex = new Map(clusters.map((c, i) => [c, i]))
  const laneGap = clusters.length ? 40 : 0

  const columns = new Map<number, MapNode[]>()
  nodes.forEach((n) => {
    const d = depth.get(n.id) ?? 0
    columns.set(d, [...(columns.get(d) ?? []), n])
  })

  const pos: Record<string, { x: number; y: number }> = {}
  columns.forEach((col, d) => {
    // Stable order: cluster then label
    const ordered = [...col].sort((a, b) => {
      const ca = clusterIndex.get(a.cluster || '') ?? -1
      const cb = clusterIndex.get(b.cluster || '') ?? -1
      if (ca !== cb) return ca - cb
      return a.label.localeCompare(b.label)
    })
    ordered.forEach((n, i) => {
      const lane = clusterIndex.get(n.cluster || '') ?? 0
      const laneOffset = clusters.length ? lane * laneGap : 0
      pos[n.id] = { x: laneOffset + i * colGap, y: d * rowGap }
    })
  })
  return pos
}

export const MASTERY_TEXT: Record<MapNode['status'], string> = {
  untested: '未检查',
  mastered: '已掌握',
  gap: '需补背景',
}

export const EDGE_KIND_LABEL: Record<MapEdgeKind, string> = {
  prereq: '先备',
  related: '相关',
  parallel: '并列',
}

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
