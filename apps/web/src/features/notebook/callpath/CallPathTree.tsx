import { Fragment, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { ChevronDown, ChevronRight, CornerDownLeft, CornerDownRight, Repeat2 } from 'lucide-react'

import type { CallNode, CallPath } from '@/types/notebook'

import {
  ancestors,
  basename,
  branchLabel,
  buildTree,
  countDescendants,
  findItem,
  loopInfo,
  outgoing,
  stepNumbers,
  type TreeItem,
} from './model'
import { Cites, KindBadge, NodeDetail, type DetailActions } from './parts'

/** Levels shown before a subtree has to be drilled into (the 360px panel cannot indent further). */
export const MAX_LEVELS = 4

export interface CallPathTreeProps extends DetailActions {
  path: CallPath
  /** Selected node (its detail expands inline). */
  selected: string | null
  onSelect: (id: string | null) => void
}

/** C: collapsible step tree for the narrow Studio panel (role=tree, keyboard navigable). */
export function CallPathTree({ path, selected, onSelect, onAsk, onOpenRef }: CallPathTreeProps) {
  const roots = useMemo(() => buildTree(path), [path])
  const numbers = useMemo(() => stepNumbers(path), [path])
  const [focusRoot, setFocusRoot] = useState<string | null>(null)
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set())
  const treeRef = useRef<HTMLDivElement>(null)

  const root = focusRoot ? findItem(roots, focusRoot) : undefined
  const visibleRoots = root ? [root] : roots
  const crumbs = root ? [...ancestors(path, root.node.id), root.node] : []
  const files = new Set(path.nodes.map((n) => n.file).filter(Boolean))

  const toggle = (id: string) =>
    setCollapsed((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const rows = [...(treeRef.current?.querySelectorAll<HTMLElement>('[role="treeitem"] > .cp-row') ?? [])]
    const index = rows.indexOf(document.activeElement as HTMLElement)
    if (index < 0) return
    const id = rows[index].dataset.id!
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      rows[Math.max(0, Math.min(rows.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1)))]?.focus()
    } else if (event.key === 'ArrowRight' && collapsed.has(id)) {
      event.preventDefault()
      toggle(id)
    } else if (event.key === 'ArrowLeft' && !collapsed.has(id) && rows[index].dataset.kids === '1') {
      event.preventDefault()
      toggle(id)
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onSelect(selected === id ? null : id)
    }
  }

  const renderItems = (items: TreeItem[], depth: number) =>
    items.map((item) => <Fragment key={item.node.id}>{renderRow(item, depth)}</Fragment>)

  function renderRow(item: TreeItem, depth: number) {
    const { node } = item
    const kids = item.children.length > 0
    const atLimit = kids && depth >= MAX_LEVELS - 1
    const open = kids && !atLimit && !collapsed.has(node.id)
    const on = selected === node.id
    const parentFile = node.parent ? path.nodes.find((n) => n.id === node.parent)?.file : null
    const crossFile = node.file && parentFile && node.file !== parentFile ? basename(node.file) : null
    const branches = node.kind === 'branch' ? outgoing(path, node.id, 'branch') : []
    const returns = outgoing(path, node.id, 'return')
    const loop = node.kind === 'loop' && kids ? loopInfo(path, item) : null

    const row = (
      <div
        className={['cp-row', on ? 'is-on' : '', node.inferred ? 'is-inferred' : ''].join(' ')}
        data-id={node.id}
        data-kids={kids ? '1' : '0'}
        tabIndex={0}
        style={{ paddingLeft: 8 + (loop ? 0 : depth * 16) }}
        onClick={() => onSelect(on ? null : node.id)}
      >
        <span className="cp-chev">
          {kids && !atLimit ? (
            <button
              type="button"
              tabIndex={-1}
              aria-label={open ? '折叠' : '展开'}
              onClick={(event) => {
                event.stopPropagation()
                toggle(node.id)
              }}
            >
              {open ? <ChevronDown aria-hidden="true" /> : <ChevronRight aria-hidden="true" />}
            </button>
          ) : null}
        </span>
        <span className={`cp-num k-${node.inferred ? 'inferred' : node.kind}`}>{numbers[node.id]}</span>
        <span className="cp-row-main">
          <span className="cp-row-title">
            {node.title}
            <KindBadge node={node} />
            {crossFile && files.size > 1 ? <span className="cp-xfile" title={node.file ?? ''}><CornerDownRight aria-hidden="true" />进入 {crossFile}</span> : null}
          </span>
          <span className="cp-row-meta">
            {node.symbol && node.symbol !== node.title ? <code className="cp-sym">{node.symbol}</code> : null}
            <Cites refs={node.refs} max={1} onOpenRef={onOpenRef} />
          </span>
        </span>
      </div>
    )

    return (
      <div role="treeitem" aria-expanded={kids && !atLimit ? open : undefined} aria-selected={on} aria-label={`第 ${numbers[node.id]} 步：${node.title}`}>
        {loop ? (
          <div className="cp-loop" style={{ marginLeft: 4 + depth * 16 }}>
            {row}
            {on ? renderInline(node, 0) : null}
            {open ? (
              <div role="group">{renderItems(item.children, depth + 1)}</div>
            ) : null}
            {open ? (
              <div className="cp-loop-foot">
                <Repeat2 aria-hidden="true" />
                {loop.back ? `回到第 ${numbers[node.id]} 步${loop.back.label ? `（${loop.back.label}）` : ''}` : '循环'}
                {loop.exit?.label ? `；${loop.exit.label}时退出` : ''}
              </div>
            ) : null}
          </div>
        ) : (
          <>
            {row}
            {on ? renderInline(node, depth) : null}
          </>
        )}
        {branches.length ? (
          <div className="cp-branches" style={{ paddingLeft: 38 + depth * 16 }}>
            {branches.map((e, i) => {
              const target = path.nodes.find((n) => n.id === e.to)
              const { badge, text } = branchLabel(e.label, i, branches.length)
              return (
                <div key={`${e.to}-${i}`} className="cp-branch">
                  <span>{badge}</span>
                  <button type="button" onClick={() => onSelect(e.to)}>
                    {text ? `${text} → ` : '→ '}第 {numbers[e.to]} 步 {target?.title}
                  </button>
                </div>
              )
            })}
          </div>
        ) : null}
        {atLimit ? (
          <button type="button" className="cp-drill" style={{ marginLeft: 38 + depth * 16 }} onClick={() => setFocusRoot(node.id)}>
            钻进这一层：还有 {countDescendants(item)} 步<ChevronRight aria-hidden="true" />
          </button>
        ) : null}
        {open && !loop ? <div role="group">{renderItems(item.children, depth + 1)}</div> : null}
        {returns.map((e, i) => (
          <div key={`r${i}`} className="cp-ret" style={{ paddingLeft: 38 + depth * 16 }}>
            <CornerDownLeft aria-hidden="true" />返回{e.label ? ` ${e.label}` : ''}给第 {numbers[e.to]} 步
          </div>
        ))}
      </div>
    )
  }

  function renderInline(node: CallNode, depth: number) {
    return (
      <div className="cp-inline" style={{ marginLeft: Math.min(38 + depth * 16, 70) }}>
        <NodeDetail path={path} node={node} numbers={numbers} compact onAsk={onAsk} onOpenRef={onOpenRef} />
      </div>
    )
  }

  return (
    <div className="cp-tree-wrap">
      {crumbs.length ? (
        <nav className="cp-crumbs" aria-label="层级">
          <button type="button" onClick={() => setFocusRoot(null)}>全部</button>
          {crumbs.map((n, i) => (
            <button
              key={n.id}
              type="button"
              className={i === crumbs.length - 1 ? 'is-on' : undefined}
              onClick={() => setFocusRoot(i === crumbs.length - 1 ? n.id : (findItem(roots, n.id)?.children.length ? n.id : null))}
            >
              {numbers[n.id]} {n.title}
            </button>
          ))}
          <span className="cp-crumbs-sp" />
          <button type="button" className="cp-up" onClick={() => setFocusRoot(crumbs.length > 1 ? crumbs[crumbs.length - 2].id : null)}>返回上层</button>
        </nav>
      ) : null}
      <div className="cp-tree" role="tree" aria-label={`${path.title} 步骤树`} ref={treeRef} onKeyDown={onKeyDown}>
        {renderItems(visibleRoots, 0)}
      </div>
    </div>
  )
}
