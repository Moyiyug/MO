import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import type { CallGraph, CallNode, CallPath } from '@/types/notebook'

import CallPathFlowchart from './CallPathFlowchart'
import { CallPathTree } from './CallPathTree'
import { CallPathPanel } from './CallPathView'
import { CodeBlock } from './parts'
import { branchLabel, buildTree, toMermaid } from './model'

beforeAll(() => {
  class RO {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  ;(globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = RO
  ;(globalThis as unknown as { DOMMatrixReadOnly: unknown }).DOMMatrixReadOnly ??= class {
    m22 = 1
    constructor() {}
  }
})

function node(id: string, title: string, extra: Partial<CallNode> = {}): CallNode {
  return {
    id,
    kind: 'step',
    title,
    symbol: `${id}_sym`,
    file: 'hnswlib/hnswalg.h',
    line_start: 100,
    line_end: 110,
    layer: 'hnswlib/hnswalg.h',
    parent: null,
    refs: ['S1.10'],
    desc: `${title}的说明`,
    debug_tip: null,
    inferred: false,
    snippet: null,
    ...extra,
  }
}

const QUERY: CallPath = {
  id: 'query',
  title: '查询 k 近邻',
  summary: '包装层 + 第 0 层束搜索',
  refs: ['S1.10'],
  files: ['hnswlib/hnswlib.h', 'hnswlib/hnswalg.h'],
  stats: { steps: 9, files: 2, loops: 1, branches: 1, inferred: 1, citations: 3 },
  nodes: [
    node('n1', '查询入口', { kind: 'entry', file: 'hnswlib/hnswlib.h', refs: ['S1.29'] }),
    node('n2', '转调不抛异常版本', { parent: 'n1', file: 'hnswlib/hnswlib.h' }),
    node('n3', '逐层下钻', { parent: 'n2', inferred: true, kind: 'inferred', snippet: null, refs: [] }),
    node('n4', '第 0 层束搜索', {
      parent: 'n3',
      debug_tip: '在 break 处看 lowerBound',
      snippet: { ref: 'S1.10', file: 'hnswlib/hnswalg.h', start: 337, end: 339, focus: 337, lines: [
        { n: 337, t: '    searchBaseLayerST(' },
        { n: 338, t: '        tableint ep_id,' },
        { n: 339, t: '        const void *data_point) const {' },
      ] },
    }),
    node('n5', '入口点可用吗？', { kind: 'branch', parent: 'n4' }),
    node('n6', '弹出最近候选', { kind: 'loop', parent: 'n4' }),
    node('n7', '读邻接表', { parent: 'n6' }),
    node('n8', '算距离', { parent: 'n6', file: 'hnswlib/space_l2.h' }),
    node('n9', '倒序填充结果', { kind: 'output', file: 'hnswlib/hnswlib.h' }),
  ],
  edges: [
    { from: 'n1', to: 'n2', kind: 'call', label: null },
    { from: 'n2', to: 'n3', kind: 'call', label: null },
    { from: 'n3', to: 'n4', kind: 'call', label: '以 ef 调用' },
    { from: 'n4', to: 'n5', kind: 'call', label: null },
    { from: 'n5', to: 'n6', kind: 'branch', label: '可用' },
    { from: 'n5', to: 'n9', kind: 'branch', label: '不可用' },
    { from: 'n6', to: 'n7', kind: 'call', label: null },
    { from: 'n7', to: 'n8', kind: 'call', label: null },
    { from: 'n8', to: 'n6', kind: 'loop_back', label: '下一轮' },
    { from: 'n6', to: 'n9', kind: 'call', label: '候选劣于第 ef 名' },
    { from: 'n4', to: 'n2', kind: 'return', label: '结果堆' },
  ],
}

const BUILD: CallPath = {
  id: 'build',
  title: '图构建',
  summary: null,
  refs: [],
  files: ['hnswlib/hnswalg.h'],
  stats: { steps: 2, files: 1, loops: 0, branches: 0, inferred: 0, citations: 1 },
  nodes: [node('b1', '插入一个点', { kind: 'entry' }), node('b2', '连边', { kind: 'output' })],
  edges: [{ from: 'b1', to: 'b2', kind: 'call', label: null }],
}

const GRAPH: CallGraph = { version: 2, origin: 'model', summary: '整体结论', refs: [], paths: [QUERY, BUILD], issues: [] }

function tree(props: Partial<Parameters<typeof CallPathTree>[0]> = {}) {
  const onAsk = vi.fn()
  const onOpenRef = vi.fn()
  const onSelect = vi.fn()
  const view = render(<CallPathTree path={QUERY} selected={null} onSelect={onSelect} onAsk={onAsk} onOpenRef={onOpenRef} {...props} />)
  return { onAsk, onOpenRef, onSelect, ...view }
}

describe('call path model', () => {
  it('splits branch labels into a badge and a condition', () => {
    expect(branchLabel('否：继续扩展', 0, 2)).toEqual({ badge: '否', text: '继续扩展' })
    expect(branchLabel('可用', 0, 2)).toEqual({ badge: '可用', text: '' })
    expect(branchLabel('候选劣于第 ef 名', 1, 2)).toEqual({ badge: '否', text: '候选劣于第 ef 名' })
    expect(branchLabel(null, 0, 3)).toEqual({ badge: '·', text: '' })
  })

  it('builds the tree from parent links and exports Mermaid with loop subgraphs and dashed inferred steps', () => {
    const roots = buildTree(QUERY)
    expect(roots.map((r) => r.node.id)).toEqual(['n1', 'n9'])
    const mmd = toMermaid(QUERY)
    expect(mmd.startsWith('flowchart TD\n')).toBe(true)
    expect(mmd.match(/flowchart/g)).toHaveLength(1) // one diagram per file
    expect(mmd).toContain('subgraph s6_body["循环体：弹出最近候选"]')
    expect(mmd).toContain('s5{"5. 入口点可用吗？')
    expect(mmd).toContain('s8 ==>|"下一轮"| s6')
    expect(mmd).toContain('style s3 stroke-dasharray')
    expect(mmd).not.toMatch(/\\n/)
  })
})

describe('CallPathTree (C)', () => {
  it('shows the first 4 levels, then drills in with breadcrumbs', () => {
    tree()
    expect(screen.getByRole('tree', { name: '查询 k 近邻 步骤树' })).toBeInTheDocument()
    expect(screen.getByText('第 0 层束搜索')).toBeInTheDocument()
    expect(screen.queryByText('读邻接表')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /钻进这一层：还有 4 步/ }))
    const crumbs = screen.getByRole('navigation', { name: '层级' })
    expect(within(crumbs).getByText('4 第 0 层束搜索')).toBeInTheDocument()
    expect(screen.getByText('读邻接表')).toBeInTheDocument()
    expect(screen.queryByText('查询入口')).not.toBeInTheDocument()
    // loop container + branch rows
    expect(screen.getByText(/回到第 6 步（下一轮）；候选劣于第 ef 名时退出/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^→ 第 6 步 弹出最近候选/ })).toBeInTheDocument()
    expect(screen.getByText(/进入 space_l2\.h/)).toBeInTheDocument()
    fireEvent.click(within(crumbs).getByText('全部'))
    expect(screen.getByText('查询入口')).toBeInTheDocument()
  })

  it('marks inferred steps, shows returns and lets the user collapse a subtree', () => {
    tree()
    const inferred = screen.getByRole('treeitem', { name: '第 3 步：逐层下钻' })
    expect(within(inferred).getAllByText('推断').length).toBeGreaterThan(0)
    expect(screen.getByText(/返回 结果堆给第 2 步/)).toBeInTheDocument()
    const entry = screen.getByRole('treeitem', { name: '第 1 步：查询入口' })
    expect(entry).toHaveAttribute('aria-expanded', 'true')
    fireEvent.click(within(entry).getAllByRole('button', { name: '折叠' })[0])
    expect(screen.queryByText('转调不抛异常版本')).not.toBeInTheDocument()
  })

  it('expands real code inline and wires ask / open-ref', () => {
    const { onAsk, onOpenRef } = tree({ selected: 'n4' })
    expect(screen.getByText('hnswlib/hnswalg.h:337–339')).toBeInTheDocument()
    expect(screen.getByText('337').closest('.cp-ln')).toHaveClass('is-focus')
    expect(screen.getByText('在 break 处看 lowerBound')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /在对话里讲解/ }))
    expect(onAsk).toHaveBeenCalledWith(expect.objectContaining({ id: 'n4' }))
    fireEvent.click(screen.getAllByRole('button', { name: '查看来源 S1.29' })[0])
    expect(onOpenRef).toHaveBeenCalledWith('S1.29')
  })

  it('is keyboard navigable', () => {
    const { onSelect } = tree()
    const rows = document.querySelectorAll<HTMLElement>('.cp-row')
    rows[0].focus()
    fireEvent.keyDown(rows[0], { key: 'ArrowDown' })
    expect(document.activeElement).toBe(rows[1])
    fireEvent.keyDown(rows[1], { key: 'Enter' })
    expect(onSelect).toHaveBeenCalledWith('n2')
  })
})

describe('CallPathPanel', () => {
  it('switches paths, explains a step in chat and opens the fullscreen flowchart', async () => {
    const onAsk = vi.fn()
    render(<CallPathPanel graph={GRAPH} title="调用路径导览" onAsk={onAsk} onOpenRef={vi.fn()} />)
    expect(screen.getByText('包装层 + 第 0 层束搜索')).toBeInTheDocument()
    expect(screen.getByText('跨 2 个文件')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: /图构建/ }))
    expect(screen.getByText('整体结论')).toBeInTheDocument()
    fireEvent.click(screen.getByText('插入一个点'))
    fireEvent.click(screen.getByRole('button', { name: /在对话里讲解/ }))
    expect(onAsk.mock.calls[0][0]).toContain('在「图构建」这条调用路径里，第 1 步「插入一个点」')
    fireEvent.click(screen.getByRole('button', { name: /全屏查看流程图/ }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('第 1 步 · 点击节点查看')).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole('button', { name: '关闭详情' }))
    expect(within(dialog).getByText(/点任意节点/)).toBeInTheDocument()
    expect(within(dialog).getByRole('button', { name: /收回侧栏/ })).toBeInTheDocument()
  })

  it('moves between path tabs with arrow keys and fades the overflowing edge', () => {
    render(<CallPathPanel graph={GRAPH} title="t" onAsk={vi.fn()} onOpenRef={vi.fn()} />)
    const list = screen.getByRole('tablist')
    const tabs = within(list).getAllByRole('tab')
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true')
    expect(tabs[1]).toHaveAttribute('tabindex', '-1')
    fireEvent.keyDown(list, { key: 'ArrowRight' })
    expect(within(list).getAllByRole('tab')[1]).toHaveAttribute('aria-selected', 'true')
    expect(document.activeElement).toBe(within(list).getAllByRole('tab')[1])
    fireEvent.keyDown(list, { key: 'ArrowRight' })
    expect(within(list).getAllByRole('tab')[0]).toHaveAttribute('aria-selected', 'true')
    Object.defineProperty(list, 'scrollWidth', { configurable: true, value: 600 })
    Object.defineProperty(list, 'clientWidth', { configurable: true, value: 300 })
    fireEvent.scroll(list)
    expect(list).toHaveAttribute('data-fade-end')
    expect(list).not.toHaveAttribute('data-fade-start')
  })

  it('labels old notes as a linear fallback', () => {
    render(<CallPathPanel graph={{ ...GRAPH, origin: 'fallback', fallback: 'linear' }} title="t" onAsk={vi.fn()} onOpenRef={vi.fn()} />)
    expect(screen.getByText(/旧版笔记：按走读顺序画成一条直链/)).toBeInTheDocument()
  })

  it('says why a chain replaced the graph when the structured pass failed', () => {
    const partial = '生成流程图时模型多次出错，先按文字导览画出线性步骤，可重新生成'
    render(<CallPathPanel graph={{ ...GRAPH, origin: 'fallback', fallback: 'linear', partial }} title="t" onAsk={vi.fn()} onOpenRef={vi.fn()} />)
    expect(screen.getByText(/模型多次出错.*文字导览已完整保留/)).toBeInTheDocument()
    expect(screen.queryByText(/旧版笔记/)).not.toBeInTheDocument()
  })
})

describe('CallPathFlowchart (A)', () => {
  it('lays out nodes with elk, draws the loop group and selects on click', async () => {
    const onSelect = vi.fn()
    render(
      <div style={{ width: 1000, height: 800 }}>
        <CallPathFlowchart path={QUERY} selected={null} onSelect={onSelect} />
      </div>,
    )
    await screen.findByText('第 0 层束搜索', {}, { timeout: 8000 })
    const card = document.querySelector<HTMLElement>('[data-id="n4"]')!
    expect(card).toHaveAttribute('aria-label', '第 4 步：第 0 层束搜索')
    expect(document.querySelector('[data-id="n3"] .cp-fnode')).toHaveClass('is-inferred')
    expect(screen.getByText('循环体：弹出最近候选')).toBeInTheDocument()
    // edges need measured handles, which jsdom cannot provide: they are checked in the browser run
    fireEvent.click(card)
    await waitFor(() => expect(onSelect).toHaveBeenCalledWith('n4'))
  }, 15000)
})

describe('CodeBlock', () => {
  it('dedents deep C++ bodies even when a preprocessor line sits at column 0', () => {
    const snippet = {
      ref: 'S1.11', file: 'hnswlib/hnswalg.h', start: 428, end: 430, focus: 428,
      lines: [
        { n: 428, t: '                    if (flag_consider_candidate) {' },
        { n: 429, t: '                        candidate_set.emplace(-dist, candidate_id);' },
        { n: 430, t: '#ifdef USE_SSE' },
      ],
    }
    const { container } = render(<CodeBlock snippet={snippet} />)
    const texts = [...container.querySelectorAll('.cp-ln-t')].map((n) => n.textContent)
    expect(texts).toEqual(['if (flag_consider_candidate) {', '    candidate_set.emplace(-dist, candidate_id);', '#ifdef USE_SSE'])
  })
})
