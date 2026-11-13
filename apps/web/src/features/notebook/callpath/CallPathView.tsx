import { lazy, Suspense, useMemo, useRef, useState } from 'react'
import * as DialogPrimitive from '@radix-ui/react-dialog'
import { Download, Info, Maximize2, Minimize2, MousePointerClick } from 'lucide-react'

import { useNoteCallGraph } from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import type { CallGraph, CallNode, CallPath, NotebookNote } from '@/types/notebook'

import { CallPathTree } from './CallPathTree'
import { explainQuestion, stepNumbers, toMermaid } from './model'
import { Legend, NodeDetail, PathTabs, SummaryCard } from './parts'

const CallPathFlowchart = lazy(() => import('./CallPathFlowchart'))

export interface CallPathViewProps {
  notebookId: string
  note: NotebookNote
  onAsk: (question: string) => void
  onOpenRef: (ref: string) => void
}

/** Studio 调用路径: narrow step tree (C) by default, fullscreen flowchart (A) on demand — same data. */
export function CallPathView({ notebookId, note, onAsk, onOpenRef }: CallPathViewProps) {
  const query = useNoteCallGraph(notebookId, note)
  if (query.isLoading) {
    return <div className="cp-loading" aria-busy="true"><span className="mo-ring" aria-hidden="true" />正在整理调用图…</div>
  }
  return (
    <>
      {query.isError ? (
        <ActionFeedback state={query.data ? 'stale' : 'read-error'} description="无法读取调用路径。"
          action={<button type="button" className="ui-btn ui-btn--secondary" onClick={() => void query.refetch()}>重新读取调用路径</button>} />
      ) : null}
      {query.data?.paths?.length ? <CallPathPanel graph={query.data} title={note.title} onAsk={onAsk} onOpenRef={onOpenRef} /> : null}
    </>
  )
}

export function CallPathPanel({
  graph,
  title,
  onAsk,
  onOpenRef,
}: {
  graph: CallGraph
  title: string
  onAsk: (question: string) => void
  onOpenRef: (ref: string) => void
}) {
  const [active, setActive] = useState(0)
  const [selected, setSelected] = useState<string | null>(null)
  const [full, setFull] = useState(false)
  const [fullSelected, setFullSelected] = useState<string | null>(null)
  const graphTrigger = useRef<HTMLButtonElement>(null)
  const path = graph.paths[Math.min(active, graph.paths.length - 1)]
  const numbers = useMemo(() => stepNumbers(path), [path])
  const ask = (p: CallPath) => (node: CallNode) => onAsk(explainQuestion(p, node, stepNumbers(p)[node.id]))

  const changePath = (index: number) => {
    setActive(index)
    setSelected(null)
    setFullSelected(null)
  }

  const exportMermaid = () => {
    const current = graph.paths[active] ?? graph.paths[0]
    const text = toMermaid(current)
    const blob = new Blob([text], { type: 'text/plain;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${title || '调用路径'}-${current.title}.mmd`.replace(/[\\/:*?"<>|]/g, '_')
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  const selectedNode = fullSelected ? path.nodes.find((n) => n.id === fullSelected) : undefined

  return (
    <section className="cp" aria-label="调用路径">
      <PathTabs graph={graph} active={active} onChange={changePath} />
      <SummaryCard graph={graph} path={path} onOpenRef={onOpenRef} />
      {graph.partial ? (
        <p className="cp-note"><Info aria-hidden="true" />{graph.partial}。文字导览已完整保留。</p>
      ) : graph.fallback ? (
        <p className="cp-note"><Info aria-hidden="true" />旧版笔记：按走读顺序画成一条直链，没有分支和循环。重新生成可以得到完整流程图。</p>
      ) : null}
      <div className="cp-bar">
        <span className="cp-bar-hint">{path.stats.steps} 步 · 点步骤展开代码</span>
        <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" onClick={exportMermaid} title="导出 Mermaid 流程图（.mmd）">
          <Download aria-hidden="true" />Mermaid
        </button>
        <button ref={graphTrigger} type="button" className="ui-btn ui-btn--secondary ui-btn--sm" aria-haspopup="dialog" onClick={() => { setFullSelected(selected); setFull(true) }}>
          <Maximize2 aria-hidden="true" />全屏查看流程图
        </button>
      </div>
      <CallPathTree path={path} selected={selected} onSelect={setSelected} onAsk={ask(path)} onOpenRef={onOpenRef} />

      <DialogPrimitive.Root open={full} onOpenChange={setFull}>
        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="ui-overlay cp-full-overlay" />
          <DialogPrimitive.Content className="cp-full" aria-describedby={undefined} onCloseAutoFocus={(event) => {
            if (!graphTrigger.current?.isConnected || graphTrigger.current.closest('[hidden]')) return
            event.preventDefault()
            graphTrigger.current.focus({ preventScroll: true })
          }}>
            <header className="cp-full-head">
              <div className="cp-full-title">
                <span className="cp-full-crumb">Studio › 调用路径</span>
                <DialogPrimitive.Title className="cp-full-h">{title}</DialogPrimitive.Title>
              </div>
              <PathTabs graph={graph} active={active} onChange={changePath} />
              <span className="cp-full-sp" />
              <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" onClick={exportMermaid}><Download aria-hidden="true" />导出 Mermaid</button>
              <DialogPrimitive.Close className="ui-btn ui-btn--secondary ui-btn--sm"><Minimize2 aria-hidden="true" />收回侧栏</DialogPrimitive.Close>
            </header>
            <div className="cp-full-sub">
              <SummaryCard graph={graph} path={path} onOpenRef={onOpenRef} />
            </div>
            <div className="cp-full-body">
              <div className="cp-canvas">
                <div className="cp-canvas-legend"><Legend /></div>
                <Suspense fallback={<div className="cp-flow-loading"><span className="mo-ring" aria-hidden="true" />正在加载流程图…</div>}>
                  {full ? <CallPathFlowchart path={path} selected={fullSelected} onSelect={setFullSelected} /> : null}
                </Suspense>
              </div>
              <aside className={selectedNode ? 'cp-drawer is-open' : 'cp-drawer'} aria-label="步骤详情">
                {selectedNode ? (
                  <>
                    <div className="cp-drawer-k">第 {numbers[selectedNode.id]} 步 · 点击节点查看</div>
                    <NodeDetail
                      path={path}
                      node={selectedNode}
                      numbers={numbers}
                      onClose={() => setFullSelected(null)}
                      onSelect={setFullSelected}
                      onAsk={(node) => {
                        setFull(false)
                        ask(path)(node)
                      }}
                      onOpenRef={(ref) => {
                        setFull(false)
                        onOpenRef(ref)
                      }}
                    />
                  </>
                ) : (
                  <div className="cp-drawer-empty"><MousePointerClick aria-hidden="true" />点任意节点，查看真实源码片段、调试建议和前后步骤。</div>
                )}
              </aside>
            </div>
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>
      </DialogPrimitive.Root>
    </section>
  )
}
