import ELK from 'elkjs/lib/elk.bundled.js'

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

/** Approximate node box for Chinese labels (matches .mo-km-node max-width + padding). */
export const KM_NODE_W = 208
export const KM_NODE_H = 84

const ELK_OPTS: Record<string, string> = {
  'elk.algorithm': 'layered',
  'elk.direction': 'DOWN',
  'elk.edgeRouting': 'ORTHOGONAL',
  'elk.layered.spacing.nodeNodeBetweenLayers': '130',
  'elk.spacing.nodeNode': '100',
  'elk.layered.spacing.edgeNodeBetweenLayers': '44',
  'elk.spacing.edgeNode': '48',
  'elk.spacing.edgeEdge': '24',
  'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
  'elk.layered.crossingMinimization.strategy': 'LAYER_SWEEP',
  'elk.layered.cycleBreaking.strategy': 'GREEDY',
  'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
}

let elk: InstanceType<typeof ELK> | null = null

function clusterPartitions(nodes: MapNode[]) {
  const clusters = [...new Set(nodes.map((n) => n.cluster || '').filter(Boolean))]
  const clusterIndex = new Map(clusters.map((c, i) => [c, i]))
  return { clusters, clusterIndex }
}

/**
 * Sync layered top→bottom DAG layout (fallback / tests).
 * Related/parallel do not affect depth. Wider gaps + barycenter order reduce crossings.
 */
export function layoutKnowledgeMap(nodes: MapNode[], colGap = 260, rowGap = 140) {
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

  const { clusters, clusterIndex } = clusterPartitions(nodes)
  const laneGap = clusters.length ? 56 : 0

  const columns = new Map<number, MapNode[]>()
  nodes.forEach((n) => {
    const d = depth.get(n.id) ?? 0
    columns.set(d, [...(columns.get(d) ?? []), n])
  })

  const pos: Record<string, { x: number; y: number }> = {}
  const depths = [...columns.keys()].sort((a, b) => a - b)

  for (const d of depths) {
    const col = columns.get(d)!
    const ordered = [...col].sort((a, b) => {
      const parentsA = (a.prereqs || []).filter((p) => pos[p]).map((p) => pos[p].x)
      const parentsB = (b.prereqs || []).filter((p) => pos[p]).map((p) => pos[p].x)
      if (parentsA.length && parentsB.length) {
        const med = (xs: number[]) => {
          const s = [...xs].sort((x, y) => x - y)
          return s[Math.floor(s.length / 2)]
        }
        const da = med(parentsA) - med(parentsB)
        if (da !== 0) return da
      }
      const ca = clusterIndex.get(a.cluster || '') ?? -1
      const cb = clusterIndex.get(b.cluster || '') ?? -1
      if (ca !== cb) return ca - cb
      return a.label.localeCompare(b.label, 'zh')
    })
    ordered.forEach((n, i) => {
      const lane = clusterIndex.get(n.cluster || '') ?? 0
      const laneOffset = clusters.length ? lane * laneGap : 0
      pos[n.id] = { x: laneOffset + i * colGap, y: d * rowGap }
    })
  }
  return refineLayerOrder(pos, nodes, colGap)
}


/** Reorder within layers; prereq parents weighted higher than related/parallel. */
export function refineLayerOrder(
  pos: Record<string, { x: number; y: number }>,
  nodes: MapNode[],
  colGap = 280,
): Record<string, { x: number; y: number }> {
  if (!nodes.length) return pos
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const next: Record<string, { x: number; y: number }> = Object.fromEntries(
    Object.entries(pos).map(([id, p]) => [id, { ...p }]),
  )
  const layers = new Map<number, string[]>()
  for (const n of nodes) {
    const p = next[n.id]
    if (!p) continue
    const y = Math.round(p.y / 24) * 24
    layers.set(y, [...(layers.get(y) ?? []), n.id])
  }

  const median = (xs: number[]) => {
    if (!xs.length) return 0
    const s = [...xs].sort((a, b) => a - b)
    return s[Math.floor(s.length / 2)]
  }

  /** Neighbor x samples: prereq links count 3× so hierarchy wins over related. */
  const samplesFor = (id: string): number[] => {
    const node = byId.get(id)
    if (!node) return []
    const xs: number[] = []
    const push = (oid: string, w: number) => {
      const p = next[oid]
      if (!p) return
      for (let i = 0; i < w; i++) xs.push(p.x)
    }
    for (const p of node.prereqs || []) push(p, 3)
    for (const other of nodes) {
      if ((other.prereqs || []).includes(id)) push(other.id, 3)
    }
    for (const p of node.related || []) push(p, 1)
    for (const p of node.parallel || []) push(p, 1)
    return xs
  }

  const ys = [...layers.keys()].sort((a, b) => a - b)
  for (let iter = 0; iter < 8; iter++) {
    for (const y of ys) {
      const ids = layers.get(y)!
      if (ids.length === 1) {
        const id = ids[0]
        const xs = samplesFor(id)
        if (xs.length) {
          next[id] = { x: next[id].x * 0.3 + median(xs) * 0.7, y: next[id].y }
        }
        continue
      }
      const scored = ids.map((id) => {
        const xs = samplesFor(id)
        return { id, med: xs.length ? median(xs) : next[id].x }
      })
      scored.sort((a, b) => a.med - b.med || a.id.localeCompare(b.id))
      const width = (scored.length - 1) * colGap
      const center = scored.reduce((s, c) => s + c.med, 0) / scored.length
      const start = center - width / 2
      scored.forEach((s, i) => {
        next[s.id] = { x: start + i * colGap, y: next[s.id].y }
      })
    }
  }
  return next
}

/**
 * ELK layered layout (preferred). Only prereq edges constrain layers so related/parallel
 * stay visual and do not force false ranks; theme clusters become partitions (swimlanes).
 */
export async function layoutKnowledgeMapAsync(
  nodes: MapNode[],
  explicitEdges?: MapEdge[],
): Promise<Record<string, { x: number; y: number }>> {
  if (!nodes.length) return {}
  try {
    if (!elk) elk = new ELK()
    const { clusters, clusterIndex } = clusterPartitions(nodes)
    const prereqEdges = collectMapEdges(nodes, explicitEdges).filter((e) => e.kind === 'prereq')
    const opts = { ...ELK_OPTS }
    if (clusters.length) opts['elk.partitioning.activate'] = 'true'

    const res = await elk.layout({
      id: 'root',
      layoutOptions: opts,
      children: nodes.map((n) => {
        const child: {
          id: string
          width: number
          height: number
          layoutOptions?: Record<string, string>
        } = { id: n.id, width: KM_NODE_W, height: KM_NODE_H }
        if (clusters.length) {
          child.layoutOptions = {
            'partitioning.partition': String(clusterIndex.get(n.cluster || '') ?? 0),
          }
        }
        return child
      }),
      edges: prereqEdges.map((e) => ({
        id: e.id,
        sources: [e.source],
        targets: [e.target],
      })),
    })

    const pos: Record<string, { x: number; y: number }> = {}
    for (const c of (res.children ?? []) as { id: string; x?: number; y?: number }[]) {
      pos[c.id] = { x: c.x ?? 0, y: c.y ?? 0 }
    }
    if (Object.keys(pos).length === nodes.length) return refineLayerOrder(pos, nodes)
  } catch {
    // fall through to sync layout
  }
  return refineLayerOrder(layoutKnowledgeMap(nodes), nodes)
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
