import { describe, expect, it } from 'vitest'

import type { RepoRanking } from '@/types'

import { bandOf, leaders, verdictSentence } from './comparisonModel'

function ranking(name: string, total: number): RepoRanking {
  return { repo_url: name, repo_name: name, weighted_total: total, per_dimension: {} }
}

describe('comparisonModel', () => {
  it('bands scores at 0.75 and 0.5', () => {
    expect(bandOf(0.75)).toBe('good')
    expect(bandOf(0.9)).toBe('good')
    expect(bandOf(0.5)).toBe('fair')
    expect(bandOf(0.74)).toBe('fair')
    expect(bandOf(0.49)).toBe('weak')
  })

  it('marks only a strict highest score as the leader', () => {
    expect(leaders([0.9, 0.6])).toEqual(new Set([0]))
    expect(leaders([0.7, 0.7])).toEqual(new Set())
  })

  it('writes a verdict for empty, single, close, and clear rankings', () => {
    expect(verdictSentence([])).toBe('')
    expect(verdictSentence([ranking('只有甲', 0.4)])).toBe('仅有一个方案：只有甲')
    expect(verdictSentence([ranking('甲', 0.8), ranking('乙', 0.78)])).toBe('甲 与 乙 总分接近，请结合场景选择')
    expect(verdictSentence([ranking('乙', 0.4), ranking('甲', 0.8)])).toBe('当前权重下 甲 得分最高（0.80）')
  })
})
