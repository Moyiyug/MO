import type { RepoRanking } from '@/types'

export type ScoreBand = 'good' | 'fair' | 'weak'

export const BAND_TEXT: Record<ScoreBand, string> = {
  good: '表现好',
  fair: '表现一般',
  weak: '偏弱',
}

/** 分数区间推导的短句，不是模型写的结论。 */
export function bandOf(score: number): ScoreBand {
  if (score >= 0.75) return 'good'
  if (score >= 0.5) return 'fair'
  return 'weak'
}

/** 最高分的下标。全部分数相同则不标领先。 */
export function leaders(scores: number[]): Set<number> {
  if (scores.length === 0) return new Set()
  const max = Math.max(...scores)
  if (scores.every((score) => score === max)) return new Set()
  const indexes = new Set<number>()
  scores.forEach((score, index) => {
    if (score === max) indexes.add(index)
  })
  return indexes
}

export function verdictSentence(rankings: RepoRanking[]): string {
  if (rankings.length === 0) return ''
  if (rankings.length === 1) return `仅有一个方案：${rankings[0].repo_name}`
  const ordered = [...rankings].sort((left, right) => right.weighted_total - left.weighted_total)
  const first = ordered[0]
  const second = ordered[1]
  if (first.weighted_total - second.weighted_total < 0.03) {
    return `${first.repo_name} 与 ${second.repo_name} 总分接近，请结合场景选择`
  }
  return `当前权重下 ${first.repo_name} 得分最高（${first.weighted_total.toFixed(2)}）`
}
