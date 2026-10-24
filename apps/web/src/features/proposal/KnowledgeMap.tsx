import { useEffect, useMemo, useState } from 'react'
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { Check, CircleHelp, MessageCircleQuestion, TriangleAlert, X } from 'lucide-react'

import type { CheckpointResult, MapEdge, MapNode } from '@/types/proposal'

import {
  EDGE_KIND_LABEL,
  MASTERY_TEXT,
  collectMapEdges,
  explainRequest,
  KM_NODE_H,
  KM_NODE_W,
  layoutKnowledgeMap,
  layoutKnowledgeMapAsync,
} from './knowledgeLayout'

type KNodeData = { node: MapNode; selected: boolean }

function KnowledgeNode({ data }: NodeProps<Node<KNodeData>>) {
  const { node, selected } = data
  const Icon = node.status === 'mastered' ? Check : node.status === 'gap' ? TriangleAlert : CircleHelp
  return (
    <div className={`mo-km-node is-${node.status} ${selected ? 'is-selected' : ''}`} data-testid={`km-node-${node.id}`}>
      <Handle type="target" position={Position.Top} className="mo-km-handle" id="t" />
      <Handle type="target" position={Position.Left} className="mo-km-handle" id="tl" />
      <span className="mo-km-node-icon" aria-hidden="true"><Icon /></span>
      <span className="mo-km-node-text">
        {node.cluster ? <em className="mo-km-cluster">{node.cluster}</em> : null}
        <strong>{node.label}</strong>
        <small>{MASTERY_TEXT[node.status]}</small>
      </span>
      <Handle type="source" position={Position.Bottom} className="mo-km-handle" id="s" />
      <Handle type="source" position={Position.Right} className="mo-km-handle" id="sr" />
    </div>
  )
}

const nodeTypes = { knowledge: KnowledgeNode }

export function persistedResult(node: MapNode): CheckpointResult | null {
  const key = node.question.answer_index
  if (!node.attempts || node.status === 'untested' || key === undefined) return null
  const mine = node.last_answer
  return {
    node_id: node.id,
    correct: mine === key,
    status: node.status,
    answer_index: key,
    explain: node.question.explain ?? '',
    your_answer: mine === null || mine === undefined ? null : node.question.options[mine] ?? null,
    correct_answer: node.question.options[key] ?? '',
  }
}

export interface KnowledgeMapProps {
  nodes: MapNode[]
  edges?: MapEdge[]
  busy?: boolean
  onAnswer: (nodeId: string, choice: number | null) => Promise<CheckpointResult | undefined>
  onAskAgent: (text: string) => void
}

export function KnowledgeMap(props: KnowledgeMapProps) {
  return (
    <ReactFlowProvider>
      <KnowledgeMapInner {...props} />
    </ReactFlowProvider>
  )
}

function FitOnLayout({ token }: { token: string }) {
  const { fitView } = useReactFlow()
  useEffect(() => {
    const id = requestAnimationFrame(() => {
      fitView({ padding: 0.22, maxZoom: 1.15, duration: 200 })
    })
    return () => cancelAnimationFrame(id)
  }, [token, fitView])
  return null
}

function KnowledgeMapInner({ nodes, edges: edgesProp, busy, onAnswer, onAskAgent }: KnowledgeMapProps) {
  const [selectedId, setSelectedId] = useState<string | null>(() => nodes.find((n) => n.status === 'untested')?.id ?? nodes[0]?.id ?? null)
  const [choice, setChoice] = useState<number | null>(null)
  const [result, setResult] = useState<CheckpointResult | null>(null)
  const [minimapOpen, setMinimapOpen] = useState(false)
  const showMinimapToggle = nodes.length > 3
  const selected = nodes.find((n) => n.id === selectedId) ?? null
  useEffect(() => {
    const prior = selected ? persistedResult(selected) : null
    setChoice(prior ? selected!.last_answer : null)
    setResult(prior)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId])

  const mapEdges = useMemo(() => collectMapEdges(nodes, edgesProp), [nodes, edgesProp])
  const [pos, setPos] = useState(() => layoutKnowledgeMap(nodes))
  useEffect(() => {
    setPos(layoutKnowledgeMap(nodes))
    let cancelled = false
    void layoutKnowledgeMapAsync(nodes, edgesProp).then((next) => {
      if (!cancelled) setPos(next)
    })
    return () => { cancelled = true }
  }, [nodes, edgesProp])

  const layoutToken = useMemo(
    () => nodes.map((n) => `${n.id}:${pos[n.id]?.x ?? 0},${pos[n.id]?.y ?? 0}`).join('|'),
    [nodes, pos],
  )

  const flowNodes = useMemo<Node<KNodeData>[]>(
    () => nodes.map((n) => ({
      id: n.id,
      type: 'knowledge',
      position: pos[n.id] ?? { x: 0, y: 0 },
      data: { node: n, selected: n.id === selectedId },
      // RF12 MiniMap reads measured ?? width ?? initialWidth; set all so nodes paint before measure.
      width: KM_NODE_W,
      height: KM_NODE_H,
      initialWidth: KM_NODE_W,
      initialHeight: KM_NODE_H,
      style: { width: KM_NODE_W, height: KM_NODE_H },
      measured: { width: KM_NODE_W, height: KM_NODE_H },
    })),
    [nodes, pos, selectedId],
  )
  const flowEdges = useMemo<Edge[]>(
    () => mapEdges.map((e) => {
      const mastered = e.kind === 'prereq' && nodes.find((x) => x.id === e.source)?.status === 'mastered'
      const animated = e.kind === 'related'
      const hierarchical = e.kind === 'prereq'
      const sy = pos[e.source]?.y ?? 0
      const ty = pos[e.target]?.y ?? 0
      const sameBand = Math.abs(sy - ty) < 48
      // Same-layer related/parallel use side handles; vertical prereq uses top/bottom.
      const sourceHandle = hierarchical ? 's' : sameBand ? 'sr' : 's'
      const targetHandle = hierarchical ? 't' : sameBand ? 'tl' : 't'
      return {
        id: e.id,
        source: e.source,
        target: e.target,
        sourceHandle,
        targetHandle,
        type: hierarchical || !sameBand ? 'smoothstep' : 'bezier',
        className: `mo-km-edge is-${e.kind} ${mastered ? 'is-mastered' : ''}`,
        animated,
        label: EDGE_KIND_LABEL[e.kind],
        labelStyle: { fontSize: 10, fill: '#5f6368' },
        labelBgStyle: { fill: '#fff', fillOpacity: 0.85 },
        labelBgPadding: [4, 2] as [number, number],
        markerEnd: e.kind === 'prereq'
          ? { type: MarkerType.ArrowClosed, width: 16, height: 16 }
          : e.kind === 'parallel'
            ? undefined
            : { type: MarkerType.ArrowClosed, width: 12, height: 12 },
        style: e.kind === 'parallel'
          ? { strokeDasharray: '6 4' }
          : e.kind === 'related'
            ? { strokeDasharray: '2 3' }
            : undefined,
      }
    }),
    [mapEdges, nodes, pos],
  )
  const counts = { mastered: nodes.filter((n) => n.status === 'mastered').length, gap: nodes.filter((n) => n.status === 'gap').length }

  const submit = async (value: number | null) => {
    if (!selected) return
    const r = await onAnswer(selected.id, value)
    if (r) setResult(r)
  }

  const nameOf = (id: string) => nodes.find((n) => n.id === id)?.label ?? id

  return (
    <div className="mo-km" aria-label="知识地图">
      <div className="mo-km-canvas">
        <ReactFlow
          nodes={flowNodes}
          edges={flowEdges}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.22, maxZoom: 1.15 }}
          minZoom={0.3}
          maxZoom={1.8}
          nodesDraggable
          nodesConnectable={false}
          onNodeClick={(_, n) => setSelectedId(n.id)}
          proOptions={{ hideAttribution: true }}
        >
          <FitOnLayout token={layoutToken} />
          <Background gap={20} size={1.2} color="var(--m3-outline-variant)" />
          <Controls showInteractive={false} position="bottom-left" />
          {showMinimapToggle && minimapOpen ? (
            <MiniMap
              key={layoutToken}
              pannable
              zoomable
              position="bottom-right"
              className="mo-km-minimap"
              ariaLabel="知识地图缩略图"
              style={{ width: 200, height: 140 }}
              offsetScale={2}
              bgColor="var(--ui-surface, #fff)"
              maskColor="rgba(47, 79, 208, 0.10)"
              nodeStrokeColor="#ffffff"
              nodeStrokeWidth={2}
              nodeBorderRadius={6}
              nodeColor={(n) => {
                const s = (n.data as KNodeData | undefined)?.node?.status
                return s === 'mastered' ? '#34a853' : s === 'gap' ? '#f29900' : '#9aa0a6'
              }}
            />
          ) : null}
        </ReactFlow>
        <div className="mo-km-legend" aria-label="图例">
          <span className="is-mastered">已掌握 {counts.mastered}</span>
          <span className="is-gap">需补背景 {counts.gap}</span>
          <span className="is-untested">未检查 {nodes.length - counts.mastered - counts.gap}</span>
          <span className="mo-km-legend-edge">→ 先备</span>
          <span className="mo-km-legend-edge is-related">⋯ 相关</span>
          <span className="mo-km-legend-edge is-parallel">– – 并列</span>
        </div>
        {showMinimapToggle ? (
          <div className="mo-km-minimap-chrome">
            {minimapOpen ? (
              <div className="mo-km-minimap-panel" role="group" aria-label="小地图">
                <header className="mo-km-minimap-panel-head">
                  <strong>小地图</strong>
                  <button type="button" aria-label="关闭小地图" onClick={() => setMinimapOpen(false)}>×</button>
                </header>
              </div>
            ) : (
              <button type="button" className="mo-km-minimap-btn" aria-expanded={false} onClick={() => setMinimapOpen(true)}>
                小地图
              </button>
            )}
          </div>
        ) : null}
      </div>
      {selected ? (
        <aside className="mo-km-card" aria-label={`检查题：${selected.label}`}>
          <header>
            <span className={`mo-km-pill is-${selected.status}`}>{MASTERY_TEXT[selected.status]}</span>
            {selected.cluster ? <span className="mo-km-pill is-cluster">{selected.cluster}</span> : null}
            <h3>{selected.label}</h3>
            {selected.summary ? <p className="mo-km-summary">{selected.summary}</p> : null}
            {selected.prereqs.length ? (
              <p className="mo-km-pre">先备：{selected.prereqs.map(nameOf).join('、')}</p>
            ) : null}
            {(selected.related || []).length ? (
              <p className="mo-km-pre">相关：{(selected.related || []).map(nameOf).join('、')}</p>
            ) : null}
            {(selected.parallel || []).length ? (
              <p className="mo-km-pre">并列：{(selected.parallel || []).map(nameOf).join('、')}</p>
            ) : null}
          </header>
          <p className="mo-km-stem">{selected.question.stem}</p>
          <div role="radiogroup" aria-label="选项" className="mo-km-options">
            {selected.question.options.map((opt, i) => {
              const state = result ? (i === result.answer_index ? 'is-right' : i === choice ? 'is-wrong' : '') : choice === i ? 'is-picked' : ''
              return (
                <button key={i} type="button" role="radio" aria-checked={choice === i} disabled={Boolean(result) || busy}
                  className={`mo-km-option ${state}`} onClick={() => setChoice(i)}>
                  <span className="mo-km-letter">{String.fromCharCode(65 + i)}</span>{opt}
                </button>
              )
            })}
          </div>
          {result ? (
            <div className={`mo-km-result ${result.correct ? 'is-right' : 'is-wrong'}`} role="status">
              <strong>{result.correct ? <><Check aria-hidden="true" />答对了</> : <><X aria-hidden="true" />这题没答对</>}</strong>
              {!result.correct ? <p>你的答案：{result.your_answer ?? '不知道'}；正确答案：{result.correct_answer}</p> : null}
              {result.explain ? <p>{result.explain}</p> : null}
              {!result.correct ? <p className="mo-km-note">已记为背景缺口，并写进研究契约的假设。</p> : null}
              <div className="mo-km-actions">
                {!result.correct ? (
                  <button type="button" className="ui-btn ui-btn--primary" onClick={() => onAskAgent(explainRequest(selected, result.your_answer, result.correct_answer))}>
                    <MessageCircleQuestion aria-hidden="true" />让 Agent 讲解
                  </button>
                ) : null}
                <button type="button" className="ui-btn ui-btn--secondary" onClick={() => setResult(null)}>再答一次</button>
              </div>
            </div>
          ) : (
            <div className="mo-km-actions">
              <button type="button" className="ui-btn ui-btn--primary" disabled={choice === null || busy} onClick={() => void submit(choice)}>提交</button>
              <button type="button" className="ui-btn ui-btn--ghost" disabled={busy} onClick={() => { setChoice(null); void submit(null) }}>不知道</button>
            </div>
          )}
        </aside>
      ) : null}
    </div>
  )
}
