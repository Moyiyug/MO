import type { CallEdge, CallNode, CallPath } from '@/types/notebook'

/** One node in the C step tree: call nesting and loop bodies both come from `parent`. */
export interface TreeItem {
  node: CallNode
  children: TreeItem[]
}

export function basename(file: string | null | undefined): string {
  if (!file) return ''
  const parts = file.split('/')
  return parts[parts.length - 1]
}

export function location(node: CallNode): string {
  if (!node.file) return ''
  const name = basename(node.file)
  if (node.line_start == null) return name
  return `${name}:${node.line_start}`
}

export function stepNumbers(path: CallPath): Record<string, number> {
  return Object.fromEntries(path.nodes.map((n, i) => [n.id, i + 1]))
}

export function nodeMap(path: CallPath): Record<string, CallNode> {
  return Object.fromEntries(path.nodes.map((n) => [n.id, n]))
}

export function buildTree(path: CallPath): TreeItem[] {
  const items = new Map<string, TreeItem>(path.nodes.map((n) => [n.id, { node: n, children: [] }]))
  const roots: TreeItem[] = []
  for (const n of path.nodes) {
    const item = items.get(n.id)!
    const parent = n.parent ? items.get(n.parent) : undefined
    if (parent && parent !== item) parent.children.push(item)
    else roots.push(item)
  }
  return roots
}

/** Ancestors of `id` (root first), following `parent`. */
export function ancestors(path: CallPath, id: string): CallNode[] {
  const byId = nodeMap(path)
  const out: CallNode[] = []
  let cur = byId[id]?.parent ? byId[byId[id].parent!] : undefined
  const guard = new Set<string>()
  while (cur && !guard.has(cur.id)) {
    guard.add(cur.id)
    out.unshift(cur)
    cur = cur.parent ? byId[cur.parent] : undefined
  }
  return out
}

export function findItem(items: TreeItem[], id: string): TreeItem | undefined {
  for (const item of items) {
    if (item.node.id === id) return item
    const hit = findItem(item.children, id)
    if (hit) return hit
  }
  return undefined
}

export function countDescendants(item: TreeItem): number {
  return item.children.reduce((sum, c) => sum + 1 + countDescendants(c), 0)
}

export function descendantIds(item: TreeItem): Set<string> {
  const out = new Set<string>()
  const walk = (it: TreeItem) => it.children.forEach((c) => { out.add(c.node.id); walk(c) })
  walk(item)
  return out
}

export function outgoing(path: CallPath, id: string, kind?: CallEdge['kind']): CallEdge[] {
  return path.edges.filter((e) => e.from === id && (!kind || e.kind === kind))
}

export function neighbours(path: CallPath, id: string): { ins: CallNode[]; outs: CallNode[] } {
  const byId = nodeMap(path)
  const uniq = (ids: string[]) => [...new Set(ids)].map((x) => byId[x]).filter(Boolean)
  return {
    ins: uniq(path.edges.filter((e) => e.to === id).map((e) => e.from)),
    outs: uniq(path.edges.filter((e) => e.from === id).map((e) => e.to)),
  }
}

/** Loop container facts: the back edge into the loop head and the exit edge out of it. */
export function loopInfo(path: CallPath, loop: TreeItem): { back: CallEdge | undefined; exit: CallEdge | undefined } {
  const body = descendantIds(loop)
  const back = path.edges.find((e) => e.kind === 'loop_back' && e.to === loop.node.id)
  const exit = path.edges.find((e) => e.from === loop.node.id && !body.has(e.to) && e.kind !== 'loop_back')
    ?? path.edges.find((e) => body.has(e.from) && !body.has(e.to) && e.to !== loop.node.id && e.kind !== 'loop_back' && e.kind !== 'return')
  return { back, exit }
}

export function pathSummary(path: CallPath): string[] {
  const s = path.stats
  const out = [`${s.steps} 步`]
  if (s.files > 1) out.push(`跨 ${s.files} 个文件`)
  if (s.loops || s.branches) out.push([s.loops ? `${s.loops} 个循环` : '', s.branches ? `${s.branches} 个分支` : ''].filter(Boolean).join(' · '))
  if (s.inferred) out.push(`${s.inferred} 处推断`)
  return out
}

function mermaidText(text: string): string {
  return text.replace(/["\n]/g, ' ').replace(/[<>]/g, (c) => (c === '<' ? '‹' : '›')).replace(/[{}|]/g, ' ')
}

/** Mermaid flowchart for one path (export only; the UI renders its own views). One diagram per file. */
export function toMermaid(path: CallPath): string {
  const items = buildTree(path)
  const nums = stepNumbers(path)
  // model ids may collide with Mermaid keywords (`end`, `graph`…): use positional ids
  const ids = Object.fromEntries(path.nodes.map((n, i) => [n.id, `s${i + 1}`]))
  const lines = ['flowchart TD', `  %% ${mermaidText(path.title)}`]
  const shape = (n: CallNode) => {
    const label = `${mermaidText(`${nums[n.id]}. ${n.title}`)}${n.symbol ? `<br/>${mermaidText(n.symbol)}` : ''}`
    if (n.kind === 'branch') return `${ids[n.id]}{"${label}"}`
    if (n.kind === 'entry' || n.kind === 'output') return `${ids[n.id]}(["${label}"])`
    return `${ids[n.id]}["${label}"]`
  }
  const emit = (list: TreeItem[], indent: string) => {
    for (const item of list) {
      lines.push(`${indent}${shape(item.node)}`)
      if (item.node.kind === 'loop' && item.children.length) {
        lines.push(`${indent}subgraph ${ids[item.node.id]}_body["循环体：${mermaidText(item.node.title)}"]`)
        emit(item.children, indent + '  ')
        lines.push(`${indent}end`)
      } else {
        emit(item.children, indent)
      }
    }
  }
  emit(items, '  ')
  for (const e of path.edges) {
    if (!ids[e.from] || !ids[e.to]) continue
    const arrow = e.kind === 'return' || e.inferred || path.nodes.find((n) => n.id === e.to)?.inferred ? '-.->' : e.kind === 'loop_back' ? '==>' : '-->'
    lines.push(`  ${ids[e.from]} ${arrow}${e.label ? `|"${mermaidText(e.label)}"|` : ''} ${ids[e.to]}`)
  }
  for (const n of path.nodes) if (n.inferred) lines.push(`  style ${ids[n.id]} stroke-dasharray: 5 4`)
  return lines.join('\n') + '\n'
}

export function explainQuestion(path: CallPath, node: CallNode, number: number): string {
  const where = [node.symbol ? `\`${node.symbol}\`` : '', node.file ? `（${location(node)}）` : ''].join('')
  return `在「${path.title}」这条调用路径里，第 ${number} 步「${node.title}」${where}做了什么？输入输出是什么，为什么这样设计？请引用代码。`
}

/** 「否：继续扩展」→ badge 否 + text 继续扩展; short labels become the badge; else 是/否 by position. */
export function branchLabel(label: string | null, index: number, count: number): { badge: string; text: string } {
  const value = (label ?? '').trim()
  const head = value.match(/^([^：:]{1,4})[：:]\s*(.+)$/)
  if (head) return { badge: head[1], text: head[2] }
  if (value && value.length <= 4) return { badge: value, text: '' }
  return { badge: count === 2 ? (['是', '否'][index] ?? '·') : '·', text: value }
}
