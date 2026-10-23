import { describe, expect, it } from 'vitest'

import type { MapNode } from '@/types/proposal'

import { explainRequest, layoutKnowledgeMap } from './knowledgeLayout'

const node = (id: string, prereqs: string[] = []): MapNode => ({
  id, label: id.toUpperCase(), summary: '', prereqs, status: 'untested', attempts: 0, last_answer: null,
  question: { stem: `${id}?`, options: ['甲', '乙'] },
})

describe('knowledge map layout', () => {
  it('places each node one row below its deepest prerequisite', () => {
    const pos = layoutKnowledgeMap([node('a'), node('b', ['a']), node('c', ['a', 'b']), node('d')])
    expect(pos.a.y).toBe(0)
    expect(pos.d.y).toBe(0)
    expect(pos.b.y).toBeGreaterThan(pos.a.y)
    expect(pos.c.y).toBeGreaterThan(pos.b.y)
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
