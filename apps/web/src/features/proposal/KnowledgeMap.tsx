import { useEffect, useMemo, useRef, useState } from 'react'
import {
  Background,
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
import { Check, CircleHelp, Maximize, MessageCircleQuestion, Minus, Plus, TriangleAlert, X } from 'lucide-react'

import { ActionFeedback } from '@/components/common/ActionFeedback'
import { notebookWriteUnconfirmed } from '@/features/notebook/notebookWrites'
import type { CheckpointResult, MapEdge, MapNode } from '@/types/proposal'

import { persistedResult } from './knowledgeResult'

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


export interface KnowledgeMapProps {
  nodes: MapNode[]
  edges?: MapEdge[]
  busy?: boolean
  defaultView?: 'list' | 'graph'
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
      fitView({ padding: 0.22, maxZoom: 1.15 })
    })
    return () => cancelAnimationFrame(id)
  }, [token, fitView])
  return null
}

function MapControls() {
  const { zoomIn, zoomOut, fitView } = useReactFlow()
  return (
    <div className="mo-km-controls" role="group" aria-label="关系图缩放">
      <button type="button" className="m3-btn m3-btn--icon" aria-label="放大关系图" onClick={() => void zoomIn()}><Plus aria-hidden="true" /></button>
      <button type="button" className="m3-btn m3-btn--icon" aria-label="缩小关系图" onClick={() => void zoomOut()}><Minus aria-hidden="true" /></button>
      <button type="button" className="m3-btn m3-btn--icon" aria-label="适应画布" onClick={() => void fitView({ padding: 0.22 })}><Maximize aria-hidden="true" /></button>
    </div>
  )
}

type Answer = { choice: number | null; result: CheckpointResult | null; error?: 'unknown' | 'failed' }

function KnowledgeMapInner({ nodes, edges: edgesProp, busy, defaultView = 'graph', onAnswer, onAskAgent }: KnowledgeMapProps) {
  const [selectedId, setSelectedId] = useState<string | null>(() => nodes.find((n) => n.status === 'untested')?.id ?? nodes[0]?.id ?? null)
  const [presentation, setPresentation] = useState(defaultView)
  const [answers, setAnswers] = useState<Record<string, Answer>>({})
  const [submitting, setSubmitting] = useState<string | null>(null)
  const locked = useRef(false)
  const [minimapOpen, setMinimapOpen] = useState(false)
  const showMinimapToggle = nodes.length > 3
  const selected = nodes.find(n => n.id === selectedId) ?? nodes[0]
  const savedResult = selected ? persistedResult(selected) : null
  const answer = selected ? answers[selected.id] ?? { choice: selected.last_answer, result: savedResult } : null
  const choice = answer?.choice ?? null
  const result = answer?.result ?? null
  const disabled = Boolean(busy || submitting)

  function setAnswer(id: string, next: Answer) {
    setAnswers(previous => ({ ...previous, [id]: next }))
  }

  const mapEdges = useMemo(() => collectMapEdges(nodes, edgesProp), [nodes, edgesProp])
  const [pos, setPos] = useState(() => layoutKnowledgeMap(nodes))
  const [laidOut, setLaidOut] = useState({ nodes, edgesProp })
  if (laidOut.nodes !== nodes || laidOut.edgesProp !== edgesProp) {
    setLaidOut({ nodes, edgesProp })
    setPos(layoutKnowledgeMap(nodes))
  }
  useEffect(() => {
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
        label: EDGE_KIND_LABEL[e.kind],
        labelStyle: { fill: 'var(--m3-on-surface-variant)' },
        labelBgStyle: { fill: 'var(--m3-surface)' },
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
    if (!selected || disabled || locked.current) return
    const id = selected.id
    locked.current = true
    setSubmitting(id)
    try {
      const receipt = await onAnswer(id, value)
      setAnswer(id, receipt?.node_id === id ? { choice: value, result: receipt } : { choice: value, result: null, error: 'unknown' })
    } catch (error) {
      setAnswer(id, { choice: value, result: null, error: notebookWriteUnconfirmed(error) ? 'unknown' : 'failed' })
    } finally {
      setSubmitting(null)
      locked.current = false
    }
  }

  const nameOf = (id: string) => nodes.find((n) => n.id === id)?.label ?? id

  return (
    <div className="mo-km" aria-label="知识地图">
      <div className="mo-km-modes" role="group" aria-label="知识地图视图">
        <button type="button" className="m3-btn m3-btn--outlined" aria-pressed={presentation === 'list'} onClick={() => setPresentation('list')}>概念列表</button>
        <button type="button" className="m3-btn m3-btn--outlined" aria-pressed={presentation === 'graph'} onClick={() => setPresentation('graph')}>关系图</button>
      </div>
      {presentation === 'list' ? (
        <ul className="mo-km-list" aria-label="概念列表">
          {nodes.map(node => <li key={node.id}><button type="button" className="mo-km-list-node"
            aria-pressed={selected?.id === node.id} onClick={() => setSelectedId(node.id)}>
            <strong>{node.label}</strong><span>{MASTERY_TEXT[node.status]}</span>
          </button></li>)}
        </ul>
      ) : <div className="mo-km-canvas">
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
          <MapControls />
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
              bgColor="var(--m3-surface)"
              maskColor="color-mix(in srgb, var(--m3-primary) 10%, transparent)"
              nodeStrokeColor="var(--m3-surface)"
              nodeStrokeWidth={2}
              nodeBorderRadius={6}
              nodeColor={(n) => {
                const s = (n.data as KNodeData | undefined)?.node?.status
                return s === 'mastered' ? 'var(--m3-ok)' : s === 'gap' ? 'var(--m3-warn)' : 'var(--m3-outline)'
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
      </div>}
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
                <label key={i} className={`mo-km-option ${state}`}>
                  <input type="radio" name={`checkpoint-${selected.id}`} checked={choice === i} disabled={Boolean(result) || disabled}
                    onChange={() => setAnswer(selected.id, { choice: i, result: null })} />
                  <span>{opt}</span>
                </label>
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
                  <button type="button" className="m3-btn m3-btn--filled" disabled={disabled} onClick={() => onAskAgent(explainRequest(selected, result.your_answer, result.correct_answer))}>
                    <MessageCircleQuestion aria-hidden="true" />让 Agent 讲解
                  </button>
                ) : null}
                <button type="button" className="m3-btn m3-btn--outlined" disabled={disabled}
                  onClick={() => setAnswer(selected.id, { choice, result: null })}>再答一次</button>
              </div>
            </div>
          ) : (
            <>
              {submitting === selected.id ? <ActionFeedback state="pending" title="正在提交答案" /> : null}
              {answer?.error === 'failed' ? <ActionFeedback state="submit-error" description="答案已保留，请重试。" /> : null}
              {answer?.error === 'unknown' ? <ActionFeedback state="unknown" description="暂时无法确认答案是否已记录。可查看进度后再继续。" /> : null}
              <div className="mo-km-actions">
                <button type="button" className="m3-btn m3-btn--filled" disabled={choice === null || disabled} onClick={() => void submit(choice)}>提交</button>
                <button type="button" className="m3-btn m3-btn--text" disabled={disabled} onClick={() => void submit(null)}>不知道</button>
              </div>
            </>
          )}
        </aside>
      ) : null}
    </div>
  )
}
