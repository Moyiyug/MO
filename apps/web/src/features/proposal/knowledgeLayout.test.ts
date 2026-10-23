import { describe, expect, it } from 'vitest'

import type { MapNode } from '@/types/proposal'

import { collectMapEdges, explainRequest, layoutKnowledgeMap } from './knowledgeLayout'

const node = (id: string, extra: Partial<MapNode> = {}): MapNode => ({
  id, label: id.toUpperCase(), summary: '', prereqs: [], status: 'untested', attempts: 0, last_answer: null,
  question: { stem: `${id}?`, options: ['甲', '乙'] },
  ...extra,
})

describe('knowledge map layout', () => {
  it('places each node one row below its deepest prerequisite (multi-parent DAG)', () => {
    const pos = layoutKnowledgeMap([node('a'), node('b', { prereqs: ['a'] }), node('c', { prereqs: ['a', 'b'] }), node('d')])
    expect(pos.a.y).toBe(0)
    expect(pos.d.y).toBe(0)
    expect(pos.b.y).toBeGreaterThan(pos.a.y)
    expect(pos.c.y).toBeGreaterThan(pos.b.y)
  })

  it('collects prereq/related/parallel edges without duplicating undirected pairs', () => {
    const edges = collectMapEdges([
      node('a'),
      node('b', { prereqs: ['a'], related: ['a'] }),
      node('c', { prereqs: ['a', 'b'], parallel: ['b'] }),
    ])
    expect(edges.filter((e) => e.kind === 'prereq')).toHaveLength(3)
    expect(edges.filter((e) => e.kind === 'related')).toHaveLength(1)
    expect(edges.filter((e) => e.kind === 'parallel')).toHaveLength(1)
  })

  it('offsets theme clusters into swimlanes', () => {
    const pos = layoutKnowledgeMap([
      node('a', { cluster: '基础' }),
      node('b', { cluster: '应用' }),
      node('c', { cluster: '基础', prereqs: ['a'] }),
    ])
    expect(pos.a.x).not.toEqual(pos.b.x)
    expect(pos.c.y).toBeGreaterThan(pos.a.y)
  })

  it('restores the last wrong attempt so the explain button survives a reload', async () => {
    const { persistedResult } = await import('./KnowledgeMap')
    const n = { ...node('a'), status: 'gap' as const, attempts: 1, last_answer: 1, question: { stem: 'a?', options: ['甲', '乙'], answer_index: 0 } }
    expect(persistedResult(n)).toMatchObject({ correct: false, your_answer: '乙', correct_answer: '甲' })
    expect(persistedResult(node('b'))).toBeNull()
  })

  it('builds an explain request with the question and both answers', () => {
    const text = explainRequest(node('a'), '乙', '甲')
    expect(text).toContain('A')
    expect(text).toContain('我的答案：乙')
    expect(text).toContain('正确答案：甲')
    expect(text).toContain('A. 甲')
  })
})
