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
  const open = (p: ProposalSummary) => navigate(routePaths.proposal(p.conversation_id), { state: { returnToPreviousEntry: true } })

  return (
    <ProposalClothReveal>
    <div className="mo-pr-history">
      <header className="mo-pr-history-bar">
        <Link to={routePaths.proposals()} className="mo-pr-history-back">
          <ArrowLeft aria-hidden="true" /> 返回
        </Link>
        <h1 className="m3-page-title">全部开题</h1>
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
        {list.isError ? (
          <div className="m3-state">
            <p role="alert">{list.data ? '开题历史刷新失败。下方显示上次加载的记录。' : '开题历史暂时无法加载。'}</p>
            <button type="button" className="m3-btn m3-btn--outlined" disabled={list.isFetching} onClick={() => void list.refetch()}>
              重试
            </button>
          </div>
        ) : null}
        {list.data && items.length === 0 && (!list.isError || sorted.length > 0) ? (
          <div className="m3-state">
            {sorted.length > 0 ? (
              <>
                <p>没有匹配的开题。</p>
                <button type="button" className="m3-btn m3-btn--outlined" onClick={() => setQ('')}>清除搜索</button>
              </>
            ) : (
              <>
                <p>还没有开题。</p>
                <Link className="m3-btn m3-btn--outlined" to={routePaths.newProposal()}>前往开题首页</Link>
              </>
            )}
          </div>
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
