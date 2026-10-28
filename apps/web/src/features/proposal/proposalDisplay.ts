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

export const STAGE_ORDER: ProposalStage[] = ['intake', 'landscape', 'converge', 'vet', 'contract']
const DAY = 86_400_000

function startOfDay(d: Date): number {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
}

/** 按「今天 / 本周 / 本月 / 更早」分组。 */
export function groupLabel(iso: string, now: Date = new Date()): string {
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return '更早'
  const today = startOfDay(now)
  if (t >= today) return '今天'
  if (t >= today - DAY) return '昨天'
  if (t >= today - 6 * DAY) return '本周'
  if (t >= today - 30 * DAY) return '本月'
  return '更早'
}

export function timeLabel(iso: string, now: Date = new Date()): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const g = groupLabel(iso, now)
  if (g === '今天' || g === '昨天')
    return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`
  if (g === '本周') return `周${'日一二三四五六'[d.getDay()]}`
  return `${d.getMonth() + 1}月${d.getDate()}日`
}

