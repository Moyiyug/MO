import type { DiscoverItem } from '@/types/notebook'

type BatchFailure = { ref: string; error?: string; detail?: string }

/** "加入 0 个，6 个失败 · 论文 4 个：… · 仓库 2 个：…" — one line per kind, distinct reasons only. */
export function summarizeFailures(added: number, failed: BatchFailure[], picked: Pick<DiscoverItem, 'kind' | 'add_ref'>[]): string {
  const kindOf = (ref: string) => picked.find((p) => p.add_ref === ref)?.kind
  const groups: Array<[string, BatchFailure[]]> = [
    ['论文', failed.filter((f) => kindOf(f.ref) === 'paper')],
    ['仓库', failed.filter((f) => kindOf(f.ref) === 'repo')],
    ['其他', failed.filter((f) => !['paper', 'repo'].includes(kindOf(f.ref) ?? ''))],
  ]
  const parts = groups
    .filter(([, list]) => list.length > 0)
    .map(([label, list]) => `${label} ${list.length} 个：${[...new Set(list.map((f) => f.detail ?? f.error ?? '未知原因'))].join('；')}`)
  return `加入 ${added} 个，${failed.length} 个失败 · ${parts.join(' · ')}`
}
