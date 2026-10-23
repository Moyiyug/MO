import { useEffect, useMemo, useState } from 'react'
import { Background, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, ReactFlowProvider, type Edge, type Node, type NodeProps } from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { Check, CircleHelp, MessageCircleQuestion, TriangleAlert, X } from 'lucide-react'

import type { CheckpointResult, MapNode } from '@/types/proposal'

import { MASTERY_TEXT, explainRequest, layoutKnowledgeMap } from './knowledgeLayout'

type KNodeData = { node: MapNode; selected: boolean }

function KnowledgeNode({ data }: NodeProps<Node<KNodeData>>) {
  const { node, selected } = data
  const Icon = node.status === 'mastered' ? Check : node.status === 'gap' ? TriangleAlert : CircleHelp
  return (
    <div className={`mo-km-node is-${node.status} ${selected ? 'is-selected' : ''}`} data-testid={`km-node-${node.id}`}>
      <Handle type="target" position={Position.Top} className="mo-km-handle" />
      <span className="mo-km-node-icon" aria-hidden="true"><Icon /></span>
      <span className="mo-km-node-text">
        <strong>{node.label}</strong>
        <small>{MASTERY_TEXT[node.status]}</small>
      </span>
      <Handle type="source" position={Position.Bottom} className="mo-km-handle" />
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

function KnowledgeMapInner({ nodes, busy, onAnswer, onAskAgent }: KnowledgeMapProps) {
  const [selectedId, setSelectedId] = useState<string | null>(() => nodes.find((n) => n.status === 'untested')?.id ?? nodes[0]?.id ?? null)
  const [choice, setChoice] = useState<number | null>(null)
  const [result, setResult] = useState<CheckpointResult | null>(null)
  const selected = nodes.find((n) => n.id === selectedId) ?? null
  // Reopening the map shows the last attempt again, so the explain button survives a reload.
  useEffect(() => {
    const prior = selected ? persistedResult(selected) : null
    setChoice(prior ? selected!.last_answer : null)
    setResult(prior)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId])

  const pos = useMemo(() => layoutKnowledgeMap(nodes), [nodes])
  const flowNodes = useMemo<Node<KNodeData>[]>(
    () => nodes.map((n) => ({ id: n.id, type: 'knowledge', position: pos[n.id] ?? { x: 0, y: 0 }, data: { node: n, selected: n.id === selectedId } })),
    [nodes, pos, selectedId],
  )
  const flowEdges = useMemo<Edge[]>(
    () => nodes.flatMap((n) => n.prereqs.map((p) => ({
      id: `${p}->${n.id}`, source: p, target: n.id, type: 'smoothstep',
      className: `mo-km-edge ${nodes.find((x) => x.id === p)?.status === 'mastered' ? 'is-mastered' : ''}`,
      markerEnd: { type: MarkerType.ArrowClosed, width: 16, height: 16 },
    }))),
    [nodes],
  )
  const counts = { mastered: nodes.filter((n) => n.status === 'mastered').length, gap: nodes.filter((n) => n.status === 'gap').length }

  const submit = async (value: number | null) => {
    if (!selected) return
    const r = await onAnswer(selected.id, value)
    if (r) setResult(r)
  }

  return (
    <div className="mo-km" aria-label="知识地图">
      <div className="mo-km-canvas">
        <ReactFlow
          nodes={flowNodes}
          edges={flowEdges}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.15, maxZoom: 1.3 }}
          minZoom={0.4}
          maxZoom={1.8}
          nodesDraggable
          nodesConnectable={false}
          onNodeClick={(_, n) => setSelectedId(n.id)}
          proOptions={{ hideAttribution: true }}
        >
          <Background gap={20} size={1.2} color="var(--m3-outline-variant)" />
          <Controls showInteractive={false} position="bottom-left" />
          <MiniMap pannable zoomable position="bottom-right" className="mo-km-minimap" maskColor="rgba(240,242,247,0.6)" nodeColor={(n) => {
            const s = (n.data as KNodeData).node.status
            return s === 'mastered' ? '#34a853' : s === 'gap' ? '#f29900' : '#9aa0a6'
          }} />
        </ReactFlow>
        <div className="mo-km-legend" aria-label="图例">
          <span className="is-mastered">已掌握 {counts.mastered}</span>
          <span className="is-gap">需补背景 {counts.gap}</span>
          <span className="is-untested">未检查 {nodes.length - counts.mastered - counts.gap}</span>
          <span className="mo-km-legend-edge">→ 先修关系</span>
        </div>
      </div>
      {selected ? (
        <aside className="mo-km-card" aria-label={`检查题：${selected.label}`}>
          <header>
            <span className={`mo-km-pill is-${selected.status}`}>{MASTERY_TEXT[selected.status]}</span>
            <h3>{selected.label}</h3>
            {selected.summary ? <p className="mo-km-summary">{selected.summary}</p> : null}
            {selected.prereqs.length ? (
              <p className="mo-km-pre">先修：{selected.prereqs.map((p) => nodes.find((n) => n.id === p)?.label ?? p).join('、')}</p>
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
