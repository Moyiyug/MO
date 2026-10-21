import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { FileCode2, GitBranch, MessageSquareText, Repeat2, Sparkles, X } from 'lucide-react'

import type { CallGraph, CallNode, CallPath, CallSnippet } from '@/types/notebook'

import { location, neighbours, pathSummary } from './model'

export function Cite({ refId, onOpenRef }: { refId: string; onOpenRef?: (ref: string) => void }) {
  if (!onOpenRef) return <span className="cp-cite">{refId}</span>
  return (
    <button
      type="button"
      className="cp-cite"
      aria-label={`查看来源 ${refId}`}
      onClick={(event) => {
        event.stopPropagation()
        onOpenRef(refId)
      }}
    >
      {refId}
    </button>
  )
}

export function Cites({ refs, max = 9, onOpenRef }: { refs: string[]; max?: number; onOpenRef?: (ref: string) => void }) {
  if (!refs.length) return null
  return (
    <span className="cp-cites">
      {refs.slice(0, max).map((r) => <Cite key={r} refId={r} onOpenRef={onOpenRef} />)}
    </span>
  )
}

export function KindBadge({ node }: { node: CallNode }) {
  const out: ReactNode[] = []
  if (node.kind === 'entry') out.push(<span key="k" className="cp-badge is-entry">入口</span>)
  if (node.kind === 'output') out.push(<span key="k" className="cp-badge is-output">输出</span>)
  if (node.kind === 'branch') out.push(<span key="k" className="cp-badge is-branch"><GitBranch aria-hidden="true" />分支</span>)
  if (node.kind === 'loop') out.push(<span key="k" className="cp-badge is-loop"><Repeat2 aria-hidden="true" />循环</span>)
  if (node.inferred) out.push(<span key="i" className="cp-badge is-inferred" title="片段里没有直接出现，按结构推断">推断</span>)
  return <>{out}</>
}

const KW = /(\/\/.*$|#.*$)|\b(if|elif|else|while|for|in|return|def|class|self|virtual|const|auto|template|bool|void|int|char|size_t|unsigned|true|false|True|False|None|nullptr|inline|static|struct|import|from|with|yield|lambda|not|and|or)\b|\b([A-Za-z_]\w*)(?=\()/g

function highlight(text: string): ReactNode[] {
  const out: ReactNode[] = []
  let last = 0
  let m: RegExpExecArray | null
  KW.lastIndex = 0
  while ((m = KW.exec(text))) {
    if (m[0].length === 0) {
      KW.lastIndex++
      continue
    }
    if (m.index > last) out.push(text.slice(last, m.index))
    const cls = m[1] ? 'cm' : m[2] ? 'kw' : 'fn'
    out.push(<span key={m.index} className={`cp-${cls}`}>{m[0]}</span>)
    last = m.index + m[0].length
  }
  out.push(text.slice(last))
  return out
}

/** Real source lines cut by the server; the focus line is the one the node is anchored to. */
export function CodeBlock({ snippet, maxLines = 99, onOpenRef }: { snippet: CallSnippet; maxLines?: number; onOpenRef?: (ref: string) => void }) {
  const lines = snippet.lines.slice(0, maxLines)
  // preprocessor lines (#ifdef …) sit at column 0 and would cancel the dedent
  const indent = Math.min(...lines.filter((l) => l.t.trim() && !l.t.trimStart().startsWith('#')).map((l) => l.t.match(/^\s*/)![0].length), 99)
  return (
    <div className="cp-code">
      <div className="cp-code-head">
        <span>{snippet.file}:{snippet.start}–{snippet.end}</span>
        <Cite refId={snippet.ref} onOpenRef={onOpenRef} />
      </div>
      <pre>
        {lines.map((l) => (
          <div key={l.n} className={l.n === snippet.focus ? 'cp-ln is-focus' : 'cp-ln'}>
            <span className="cp-ln-n">{l.n}</span>
            <span className="cp-ln-t">{highlight(indent < 99 ? l.t.slice(Math.min(indent, l.t.match(/^\s*/)![0].length)) : l.t)}</span>
          </div>
        ))}
      </pre>
    </div>
  )
}

export interface DetailActions {
  onAsk: (node: CallNode) => void
  onOpenRef: (ref: string) => void
}

export function NodeDetail({
  path,
  node,
  numbers,
  compact,
  onClose,
  onSelect,
  onAsk,
  onOpenRef,
}: {
  path: CallPath
  node: CallNode
  numbers: Record<string, number>
  compact?: boolean
  onClose?: () => void
  onSelect?: (id: string) => void
} & DetailActions) {
  const { ins, outs } = neighbours(path, node.id)
  const snippetRef = node.snippet?.ref ?? node.refs[0]
  return (
    <div className={compact ? 'cp-detail is-compact' : 'cp-detail'}>
      {!compact ? (
        <div className="cp-detail-head">
          <h3>{node.title}</h3>
          {onClose ? (
            <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label="关闭详情" onClick={onClose}>
              <X aria-hidden="true" />
            </button>
          ) : null}
        </div>
      ) : null}
      {!compact ? (
        <div className="cp-detail-meta">
          <KindBadge node={node} />
          {node.symbol ? <code className="cp-sym">{node.symbol}</code> : null}
          {node.file ? <span className="cp-file">{location(node)}</span> : null}
        </div>
      ) : null}
      {node.desc ? (
        <p className="cp-detail-desc">
          {node.desc}
          <Cites refs={node.refs} onOpenRef={onOpenRef} />
        </p>
      ) : null}
      {node.snippet ? (
        <CodeBlock snippet={node.snippet} onOpenRef={onOpenRef} maxLines={compact ? 10 : 99} />
      ) : (
        <p className="cp-detail-nocode">
          {node.inferred ? '这一步在已勾选的来源里找不到对应源码，是按结构推断的，没有代码片段。' : '这一步没有定位到具体行，可点引用标签查看来源。'}
        </p>
      )}
      {node.debug_tip ? (
        <div className="cp-tip">
          <b>调试时看这里</b>
          {node.debug_tip}
        </div>
      ) : null}
      {!compact && (ins.length || outs.length) ? (
        <div className="cp-nbrs">
          {ins.length ? (
            <div>
              <span>从</span>
              {ins.map((x) => (
                <button key={x.id} type="button" className="cp-nb" onClick={() => onSelect?.(x.id)}>{numbers[x.id]} · {x.title}</button>
              ))}
            </div>
          ) : null}
          {outs.length ? (
            <div>
              <span>到</span>
              {outs.map((x) => (
                <button key={x.id} type="button" className="cp-nb" onClick={() => onSelect?.(x.id)}>{numbers[x.id]} · {x.title}</button>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
      <div className="cp-detail-acts">
        <button type="button" className="ui-btn ui-btn--primary ui-btn--sm" onClick={() => onAsk(node)}>
          <MessageSquareText aria-hidden="true" />在对话里讲解
        </button>
        {snippetRef ? (
          <button type="button" className="ui-btn ui-btn--secondary ui-btn--sm" onClick={() => onOpenRef(snippetRef)}>
            <FileCode2 aria-hidden="true" />在左栏打开代码
          </button>
        ) : null}
      </div>
    </div>
  )
}

export function SummaryCard({ graph, path, onOpenRef }: { graph: CallGraph; path: CallPath; onOpenRef?: (ref: string) => void }) {
  const text = path.summary || graph.summary
  const refs = path.summary ? path.refs : graph.refs
  return (
    <div className="cp-summary">
      <div className="cp-summary-k"><Sparkles aria-hidden="true" />一句话结论</div>
      {text ? (
        <p>
          {text}
          <Cites refs={refs} onOpenRef={onOpenRef} />
        </p>
      ) : (
        <p className="cp-summary-empty">{path.title}：从「{path.nodes[0]?.title}」到「{path.nodes[path.nodes.length - 1]?.title}」。</p>
      )}
      <div className="cp-summary-meta">
        {pathSummary(path).map((x) => <span key={x}>{x}</span>)}
      </div>
    </div>
  )
}

export function PathTabs({ graph, active, onChange }: { graph: CallGraph; active: number; onChange: (index: number) => void }) {
  const box = useRef<HTMLDivElement>(null)
  const [fade, setFade] = useState({ start: false, end: false })
  const count = graph.paths.length

  useEffect(() => {
    const el = box.current
    if (!el) return
    const update = () => {
      const max = el.scrollWidth - el.clientWidth
      setFade({ start: el.scrollLeft > 2, end: max - el.scrollLeft > 2 })
    }
    update()
    el.addEventListener('scroll', update, { passive: true })
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(update)
    observer?.observe(el)
    return () => {
      el.removeEventListener('scroll', update)
      observer?.disconnect()
    }
  }, [count])

  useEffect(() => {
    const tab = box.current?.querySelectorAll<HTMLElement>('[role="tab"]')[active]
    tab?.scrollIntoView?.({ block: 'nearest', inline: 'nearest', behavior: 'smooth' })
  }, [active])

  if (count < 2) return null
  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    event.preventDefault()
    const next = (active + step + count) % count
    onChange(next)
    box.current?.querySelectorAll<HTMLElement>('[role="tab"]')[next]?.focus()
  }
  return (
    <div
      ref={box}
      className="cp-tabs"
      role="tablist"
      aria-label="调用路径"
      data-fade-start={fade.start || undefined}
      data-fade-end={fade.end || undefined}
      onKeyDown={onKey}
    >
      {graph.paths.map((p, i) => (
        <button
          key={p.id}
          type="button"
          role="tab"
          aria-selected={i === active}
          tabIndex={i === active ? 0 : -1}
          title={p.title}
          className={i === active ? 'cp-tab is-on' : 'cp-tab'}
          onClick={() => onChange(i)}
        >
          <span className="cp-tab-t">{p.title}</span>
          <small>{p.stats.steps} 步</small>
        </button>
      ))}
    </div>
  )
}

export function Legend() {
  return (
    <div className="cp-legend" aria-hidden="true">
      <span><i />调用</span>
      <span><i className="is-dashed" />推断</span>
      <span><i className="is-loop" />循环回边</span>
      <span><i className="is-branch" />分支</span>
    </div>
  )
}
