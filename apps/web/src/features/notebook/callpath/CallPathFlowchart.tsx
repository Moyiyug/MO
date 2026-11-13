import { useEffect, useMemo, useRef, useState } from 'react'
import {
  BaseEdge,
  Controls,
  EdgeLabelRenderer,
  Handle,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import ELK from 'elkjs/lib/elk.bundled.js'
import { Repeat2 } from 'lucide-react'

import type { CallNode, CallPath } from '@/types/notebook'

import { buildTree, location, stepNumbers, type TreeItem } from './model'
import { Cites, KindBadge } from './parts'

const NODE_W = 300
const NODE_H = 76
const OPTS: Record<string, string> = {
  'elk.algorithm': 'layered',
  'elk.direction': 'DOWN',
  'elk.hierarchyHandling': 'INCLUDE_CHILDREN',
  'elk.edgeRouting': 'ORTHOGONAL',
  'elk.json.edgeCoords': 'ROOT',
  'elk.json.shapeCoords': 'ROOT',
  'elk.edgeLabels.inline': 'true',
  'elk.layered.spacing.nodeNodeBetweenLayers': '40',
  'elk.spacing.nodeNode': '48',
  'elk.layered.spacing.edgeNodeBetweenLayers': '22',
  'elk.spacing.edgeNode': '24',
  'elk.spacing.edgeEdge': '16',
  'elk.spacing.edgeLabel': '6',
  'elk.layered.cycleBreaking.strategy': 'MODEL_ORDER',
  'elk.layered.considerModelOrder.strategy': 'NODES_AND_EDGES',
  'elk.layered.nodePlacement.strategy': 'NETWORK_SIMPLEX',
}

let elk: InstanceType<typeof ELK> | null = null

interface Pt { x: number; y: number }
interface Layout {
  nodes: { id: string; x: number; y: number; w: number; h: number; group: boolean }[]
  edges: { id: string; pts: Pt[]; label?: Pt }[]
}

function labelWidth(text: string): number {
  let w = 20
  for (const ch of text) w += /[\u3000-\u9fff\uff00-\uffef]/.test(ch) ? 12 : 7
  return w
}

/** Loop groups: each loop node with a body gets a box holding its descendants. */
function groupsOf(roots: TreeItem[]): { groupOf: Record<string, string | undefined>; groups: { id: string; loop: CallNode; parent?: string }[] } {
  const groupOf: Record<string, string | undefined> = {}
  const groups: { id: string; loop: CallNode; parent?: string }[] = []
  const walk = (items: TreeItem[], current: string | undefined) => {
    for (const item of items) {
      groupOf[item.node.id] = current
      if (item.node.kind === 'loop' && item.children.length) {
        const id = `g_${item.node.id}`
        groups.push({ id, loop: item.node, parent: current })
        walk(item.children, id)
      } else {
        walk(item.children, current)
      }
    }
  }
  walk(roots, undefined)
  return { groupOf, groups }
}

async function runLayout(path: CallPath): Promise<Layout> {
  if (!elk) elk = new ELK()
  const { groupOf, groups } = groupsOf(buildTree(path))
  type ElkChild = { id: string; width?: number; height?: number; layoutOptions?: Record<string, string>; children?: ElkChild[] }
  const box: Record<string, ElkChild> = {}
  const root: ElkChild = { id: 'root', children: [] }
  for (const g of groups) box[g.id] = { id: g.id, layoutOptions: { 'elk.padding': '[top=44,left=20,bottom=20,right=20]' }, children: [] }
  // model order matters to ELK's cycle breaking: each loop's box goes right after its loop head
  for (const n of path.nodes) {
    const parent = groupOf[n.id]
    const holder = (parent ? box[parent] : root).children!
    holder.push({ id: n.id, width: NODE_W, height: NODE_H })
    const own = groups.find((g) => g.loop.id === n.id)
    if (own) holder.push(box[own.id])
  }
  const res = await elk.layout({
    id: 'root',
    layoutOptions: OPTS,
    children: root.children as never,
    edges: path.edges.map((e, i) => ({
      id: `e${i}`,
      sources: [e.from],
      targets: [e.to],
      labels: e.label ? [{ id: `e${i}l`, text: e.label, width: labelWidth(e.label), height: 22 }] : [],
    })),
  })
  const nodes: Layout['nodes'] = []
  const walk = (c: { children?: unknown[] }) => {
    for (const k of (c.children ?? []) as { id: string; x: number; y: number; width: number; height: number; children?: unknown[] }[]) {
      nodes.push({ id: k.id, x: k.x, y: k.y, w: k.width, h: k.height, group: k.id.startsWith('g_') })
      walk(k)
    }
  }
  walk(res as never)
  const edges: Layout['edges'] = []
  const walkE = (c: { edges?: unknown[]; children?: unknown[] }) => {
    for (const e of (c.edges ?? []) as { id: string; sections?: { startPoint: Pt; endPoint: Pt; bendPoints?: Pt[] }[]; labels?: { x: number; y: number; width: number; height: number }[] }[]) {
      const s = e.sections?.[0]
      if (!s) continue
      const l = e.labels?.[0]
      edges.push({ id: e.id, pts: [s.startPoint, ...(s.bendPoints ?? []), s.endPoint], label: l ? { x: l.x + l.width / 2, y: l.y + l.height / 2 } : undefined })
    }
    for (const k of (c.children ?? []) as { edges?: unknown[]; children?: unknown[] }[]) walkE(k)
  }
  walkE(res as never)
  return { nodes, edges }
}

function roundedPath(pts: Pt[], r = 10): string {
  let d = `M${pts[0].x},${pts[0].y}`
  for (let i = 1; i < pts.length; i++) {
    const p = pts[i]
    const prev = pts[i - 1]
    const next = pts[i + 1]
    if (!next) {
      d += ` L${p.x},${p.y}`
      break
    }
    const d1 = Math.hypot(p.x - prev.x, p.y - prev.y) || 1
    const d2 = Math.hypot(next.x - p.x, next.y - p.y) || 1
    const rr = Math.min(r, d1 / 2, d2 / 2)
    const a = { x: p.x - ((p.x - prev.x) / d1) * rr, y: p.y - ((p.y - prev.y) / d1) * rr }
    const b = { x: p.x + ((next.x - p.x) / d2) * rr, y: p.y + ((next.y - p.y) / d2) * rr }
    d += ` L${a.x},${a.y} Q${p.x},${p.y} ${b.x},${b.y}`
  }
  return d
}

type EdgeData = { pts: Pt[]; lpos?: Pt; label: string | null; kind: string; dashed: boolean }

function FlowEdge({ id, data, markerEnd }: EdgeProps) {
  const d = data as EdgeData
  const stroke = d.kind === 'loop_back' ? '#1F8072' : d.kind === 'branch' ? '#C49A45' : d.dashed ? '#A3ADBB' : '#9AA9B8'
  return (
    <>
      <BaseEdge
        id={id}
        path={roundedPath(d.pts)}
        markerEnd={markerEnd}
        style={{ stroke, strokeWidth: d.kind === 'loop_back' ? 2 : 1.6, strokeDasharray: d.dashed ? '5 4' : undefined }}
      />
      {d.label && d.lpos ? (
        <EdgeLabelRenderer>
          <div className={`cp-elabel k-${d.kind}${d.dashed ? ' is-dashed' : ''}`} style={{ transform: `translate(-50%,-50%) translate(${d.lpos.x}px,${d.lpos.y}px)` }}>
            {d.kind === 'loop_back' ? '↻ ' : ''}
            {d.label}
          </div>
        </EdgeLabelRenderer>
      ) : null}
    </>
  )
}

type CardData = { node: CallNode; number: number; selected: boolean }
type GroupData = { loop: CallNode }

function NodeCard({ data }: NodeProps) {
  const { node, number, selected } = data as CardData
  return (
    <div className={['cp-fnode', `k-${node.kind}`, node.inferred ? 'is-inferred' : '', selected ? 'is-on' : ''].join(' ')} data-step={number}>
      <Handle type="target" position={Position.Top} className="cp-handle" />
      {node.kind !== 'step' || node.inferred ? <span className="cp-fnode-corner"><KindBadge node={node} /></span> : null}
      <div className="cp-fnode-t">
        <span className="cp-num">{number}</span>
        <span className="cp-fnode-title">{node.title}</span>
      </div>
      <div className="cp-fnode-m">
        {node.symbol && node.symbol !== node.title ? <code className="cp-sym">{node.symbol}</code> : null}
        {node.file ? <span className="cp-file">{location(node)}</span> : null}
        <Cites refs={node.refs} max={2} />
      </div>
      <Handle type="source" position={Position.Bottom} className="cp-handle" />
    </div>
  )
}

function GroupBox({ data }: NodeProps) {
  const { loop } = data as GroupData
  return (
    <div className="cp-fgroup">
      <div className="cp-fgroup-head">
        <Repeat2 aria-hidden="true" />循环体：{loop.title}
        {loop.symbol ? <code>{loop.symbol}</code> : null}
      </div>
    </div>
  )
}

const nodeTypes = { card: NodeCard, group: GroupBox }
const edgeTypes = { cp: FlowEdge }

export interface CallPathFlowchartProps {
  path: CallPath
  selected: string | null
  onSelect: (id: string | null) => void
}

const READABLE_ZOOM = 0.75

function Chart({ path, selected, onSelect }: CallPathFlowchartProps) {
  const [layout, setLayout] = useState<{ path: CallPath; data: Layout } | null>(null)
  const [error, setError] = useState(false)
  const numbers = useMemo(() => stepNumbers(path), [path])
  const flow = useReactFlow()

  useEffect(() => {
    let live = true
    runLayout(path)
      .then((data) => live && setLayout({ path, data }))
      .catch(() => live && setError(true))
    return () => {
      live = false
    }
  }, [path])

  const current = layout?.path === path ? layout.data : null
  const groups = useMemo(() => groupsOf(buildTree(path)).groups, [path])

  const nodes: Node[] = useMemo(() => {
    if (!current) return []
    const byId = Object.fromEntries(path.nodes.map((n) => [n.id, n]))
    return current.nodes.map((p) => {
      if (p.group) {
        const g = groups.find((x) => x.id === p.id)!
        return { id: p.id, type: 'group', position: { x: p.x, y: p.y }, data: { loop: g.loop }, style: { width: p.w, height: p.h }, zIndex: 0, draggable: false, selectable: false, focusable: false }
      }
      return {
        id: p.id,
        type: 'card',
        position: { x: p.x, y: p.y },
        data: { node: byId[p.id], number: numbers[p.id], selected: selected === p.id },
        ariaLabel: `第 ${numbers[p.id]} 步：${byId[p.id].title}${selected === p.id ? '（已选中）' : ''}`,
        style: { width: p.w, height: p.h },
        zIndex: 2,
        draggable: false,
        selectable: false,
      }
    })
  }, [current, path, groups, numbers, selected])

  const edges: Edge[] = useMemo(() => {
    if (!current) return []
    const inferred = new Set(path.nodes.filter((n) => n.inferred).map((n) => n.id))
    return current.edges.map((r) => {
      const src = path.edges[Number(r.id.slice(1))]
      const dashed = src.kind === 'return' || Boolean(src.inferred) || inferred.has(src.to) || inferred.has(src.from)
      const color = src.kind === 'loop_back' ? '#1F8072' : src.kind === 'branch' ? '#C49A45' : '#9AA9B8'
      return {
        id: r.id,
        source: src.from,
        target: src.to,
        type: 'cp',
        zIndex: 1,
        markerEnd: { type: 'arrowclosed' as never, color, width: 16, height: 16 },
        data: { pts: r.pts, lpos: r.label, label: src.label, kind: src.kind, dashed },
      }
    })
  }, [current, path])

  const box = useRef<HTMLDivElement>(null)
  const placed = useRef(false)

  useEffect(() => {
    if (!current || !selected || !placed.current) return
    const p = current.nodes.find((n) => n.id === selected)
    if (p) void flow.setCenter(p.x + p.w / 2, p.y + p.h / 2, { zoom: Math.max(flow.getZoom(), 0.8), duration: 420 })
  }, [selected, current, flow])

  /** Tall graphs would shrink to unreadable cards under fitView: start readable, at the entry (or the selection). */
  const place = () => {
    placed.current = true
    const el = box.current
    if (!current || !el) return
    const cards = current.nodes.filter((n) => !n.group)
    const all = current.nodes
    const width = Math.max(...all.map((n) => n.x + n.w)) - Math.min(...all.map((n) => n.x))
    const height = Math.max(...all.map((n) => n.y + n.h)) - Math.min(...all.map((n) => n.y))
    const fit = Math.min(el.clientWidth / (width * 1.24), el.clientHeight / (height * 1.24), 1)
    const focus = cards.find((n) => n.id === selected)
    if (focus) {
      void flow.setCenter(focus.x + focus.w / 2, focus.y + focus.h / 2, { zoom: Math.max(fit, 0.85) })
      return
    }
    if (fit >= READABLE_ZOOM) {
      void flow.fitView({ padding: 0.12, maxZoom: 1 })
      return
    }
    const entry = cards.find((n) => n.id === path.nodes[0]?.id) ?? cards[0]
    const zoom = READABLE_ZOOM
    void flow.setViewport({ x: el.clientWidth / 2 - (entry.x + entry.w / 2) * zoom, y: 56 - entry.y * zoom, zoom })
  }

  if (error) return <p className="cp-flow-error">流程图排版失败，可以先用左侧的步骤树查看。</p>
  if (!current) return <div className="cp-flow-loading" aria-busy="true"><span className="mo-ring" aria-hidden="true" />正在排版流程图…</div>
  return (
    <ReactFlow
      ref={box}
      key={path.id}
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      onInit={place}
      minZoom={0.2}
      maxZoom={1.6}
      nodesConnectable={false}
      nodesDraggable={false}
      elementsSelectable={false}
      ariaLabelConfig={{
        'controls.ariaLabel': '流程图视图操作',
        'controls.zoomIn.ariaLabel': '放大流程图',
        'controls.zoomOut.ariaLabel': '缩小流程图',
        'controls.fitView.ariaLabel': '查看完整流程图',
      }}
      onNodeClick={(_e, node) => {
        if (node.type === 'card') onSelect(node.id === selected ? null : node.id)
      }}
      onPaneClick={() => onSelect(null)}
      proOptions={{ hideAttribution: false }}
    >
      <Controls showInteractive={false} position="bottom-left" />
    </ReactFlow>
  )
}

/** A: vertical flowchart (elkjs layout, React Flow canvas). Loaded lazily with the fullscreen view. */
export default function CallPathFlowchart(props: CallPathFlowchartProps) {
  return (
    <ReactFlowProvider>
      <Chart {...props} />
    </ReactFlowProvider>
  )
}
