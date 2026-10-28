import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, Search } from 'lucide-react'

import { useProposals } from '@/api/proposals'
import { routePaths } from '@/app/routePaths'
import { LoaderBlock } from '@/components/ui/loading'
import type { ProposalSummary } from '@/types/proposal'

import { ProposalCard } from './ProposalCard'
import { ProposalClothReveal } from './ProposalClothReveal'
import { STAGE_ZH, displayTitle } from './proposalDisplay'

export function ProposalHistoryView() {
  const list = useProposals()
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const sorted = useMemo(() => {
    const rows = [...(list.data ?? [])]
    rows.sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)))
    return rows
  }, [list.data])
  const items = useMemo(() => {
    const needle = q.trim().toLowerCase()
    if (!needle) return sorted
    return sorted.filter((p) =>
      `${displayTitle(p)} ${p.seed} ${p.direction ?? ''} ${STAGE_ZH[p.stage]}`.toLowerCase().includes(needle),
    )
  }, [sorted, q])
  const open = (p: ProposalSummary) => navigate(routePaths.agent.conversation(p.conversation_id))

  return (
    <ProposalClothReveal>
    <div className="mo-pr-history">
      <header className="mo-pr-history-bar">
        <Link to={routePaths.proposals()} className="mo-pr-history-back">
          <ArrowLeft aria-hidden="true" /> 返回
        </Link>
        <h1>全部开题</h1>
        <label className="mo-pr-history-search">
          <Search aria-hidden="true" />
          <input
            aria-label="搜索开题"
            placeholder="搜索标题或想法"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </label>
      </header>
      <section className="mo-pr-history-grid" aria-label="开题列表">
        {list.isLoading ? <LoaderBlock /> : null}
        {!list.isLoading && items.length === 0 ? (
          <p className="mo-pr-gemini-muted">{q ? '没有匹配的开题。' : '还没有开题。'}</p>
        ) : null}
        <ul>
          {items.map((p) => (
            <li key={p.id}>
              <ProposalCard proposal={p} variant="grid" onOpen={open} />
            </li>
          ))}
        </ul>
      </section>
    </div>
    </ProposalClothReveal>
  )
}
