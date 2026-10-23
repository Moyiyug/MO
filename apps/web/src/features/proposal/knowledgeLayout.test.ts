import { describe, expect, it } from 'vitest'

import type { MapNode } from '@/types/proposal'

import { explainRequest, layoutKnowledgeMap } from './knowledgeLayout'

const node = (id: string, prereqs: string[] = []): MapNode => ({
  id, label: id.toUpperCase(), summary: '', prereqs, status: 'untested', attempts: 0, last_answer: null,
  question: { stem: `${id}?`, options: ['甲', '乙'] },
})

describe('knowledge map layout', () => {
  it('places each node one column right of its deepest prerequisite', () => {
    const pos = layoutKnowledgeMap([node('a'), node('b', ['a']), node('c', ['a', 'b']), node('d')])
    expect(pos.a.x).toBe(0)
    expect(pos.d.x).toBe(0)
    expect(pos.b.x).toBeGreaterThan(pos.a.x)
    expect(pos.c.x).toBeGreaterThan(pos.b.x)
  })

  it('builds an explain request with the question and both answers', () => {
    const text = explainRequest(node('a'), '乙', '甲')
    expect(text).toContain('A')
    expect(text).toContain('我的答案：乙')
    expect(text).toContain('正确答案：甲')
    expect(text).toContain('A. 甲')
  })
})
