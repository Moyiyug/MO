import type { ProposalStage, ProposalSummary } from '@/types/proposal'

export const STAGE_ZH = {
  intake: '起点',
  landscape: '全景',
  converge: '收敛',
  vet: '质询',
  contract: '契约',
} as const satisfies Record<ProposalStage, string>

export const RECENT_N = 4

export function displayTitle(p: ProposalSummary): string {
  const t = (p.title || '').trim()
  if (t && !t.startsWith('开题：') && !t.startsWith('开题:')) return t
  const seed = (p.seed || '').trim()
  if (seed) return seed.length > 42 ? `${seed.slice(0, 42)}…` : seed
  return t || '未命名开题'
}
