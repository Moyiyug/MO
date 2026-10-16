import type { CardField, PaperCard, PaperRole, PaperScoutResult, ReportSnapshot, SourceStatus } from '@/types'

export interface PaperLinkBadge {
  title: string
  quote: string
  anchorId: string
}

const ROLE_ORDER: Record<PaperRole, number> = {
  original: 0,
  survey: 1,
  benchmark: 2,
  related: 3,
}

export const ROLE_LABEL: Record<PaperRole, string> = {
  original: '原始论文',
  survey: '综述',
  benchmark: '基准评测',
  related: '相关工作',
}

const SOURCE_LABEL: Record<string, string> = {
  arxiv: 'arXiv',
  openalex: 'OpenAlex',
  semantic_scholar: 'Semantic Scholar',
  crossref: 'Crossref',
}

export const FIELD_LABELS = [
  ['problem', '问题'],
  ['method', '方法'],
  ['rationale', '为什么这样设计'],
  ['setup', '实验条件'],
  ['limitations', '局限'],
] as const

export type PaperFieldName = (typeof FIELD_LABELS)[number][0]

const SKIPPED_LINE = '论文来源暂不可用，本次未做论文调研。'
const SWITCH_OFF = '未开启论文调研'

export function paperAnchorId(paperKey: string): string {
  return `paper-${paperKey.replace(/[^A-Za-z0-9]/g, '-')}`
}

export function paperChapterVisible(papers: PaperScoutResult | null | undefined): boolean {
  if (!papers) return false
  if (papers.status === 'skipped' && papers.skip_reason === SWITCH_OFF) return false
  return true
}

export function skippedPaperLine(papers: PaperScoutResult): string | null {
  if (papers.skip_reason === SWITCH_OFF) return null
  if (!papers.skip_reason || papers.skip_reason === '论文来源暂不可用') return SKIPPED_LINE
  return papers.skip_reason
}

export function primaryRole(result: PaperScoutResult, paperKey: string): PaperRole {
  const roles = result.picks.filter((pick) => pick.paper_key === paperKey).map((pick) => pick.role)
  return roles.sort((left, right) => ROLE_ORDER[left] - ROLE_ORDER[right])[0] ?? 'related'
}

export function orderedCards(result: PaperScoutResult): PaperCard[] {
  return [...result.cards].sort((left, right) => ROLE_ORDER[primaryRole(result, left.paper_key)] - ROLE_ORDER[primaryRole(result, right.paper_key)])
}

export function whySelected(result: PaperScoutResult, paperKey: string): string {
  return result.picks.filter((pick) => pick.paper_key === paperKey).map((pick) => pick.reason.trim()).filter(Boolean).join('；')
}

export function paperSummary(result: PaperScoutResult): string {
  const counts = { original: 0, survey: 0, benchmark: 0 }
  for (const pick of result.picks) {
    if (pick.role === 'original' || pick.role === 'survey' || pick.role === 'benchmark') counts[pick.role] += 1
  }
  const found = result.cards.length
  let text = `本次找到 ${found} 篇达标论文（原始论文 ${counts.original} 篇、综述 ${counts.survey} 篇、基准评测 ${counts.benchmark} 篇）。`
  if (found < 3) text += `只找到 ${found} 篇达标论文，没有为了凑数放宽标准。`
  return text
}

export function unavailableSourceNames(sourceStatus: Record<string, SourceStatus>): string[] {
  return Object.entries(sourceStatus).filter(([, status]) => status !== 'ok').map(([name]) => SOURCE_LABEL[name] ?? name)
}

export function fieldOf(card: PaperCard, name: PaperFieldName): CardField | null {
  return card[name]
}

export function papersFromSnapshot(snapshot: Pick<ReportSnapshot, 'papers' | 'provenance'>): PaperScoutResult | null | undefined {
  return snapshot.papers ?? snapshot.provenance?.usage_summary?.papers
}

export function paperLinkFor(papers: PaperScoutResult | null | undefined, repoUrl: string, stepId: string): PaperLinkBadge | undefined {
  const link = papers?.step_links.find((item) => item.repo_url === repoUrl && item.step_id === stepId)
  if (!link) return undefined
  const title = papers?.cards.find((card) => card.paper_key === link.paper_key)?.title || link.paper_key
  return {
    title: title.slice(0, 30),
    quote: link.quote.slice(0, 80),
    anchorId: paperAnchorId(link.paper_key),
  }
}
