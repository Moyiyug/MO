import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowLeft, Search, History } from 'lucide-react'

import { useProposals } from '@/api/proposals'
import { routePaths } from '@/app/routePaths'
import { LoaderBlock } from '@/components/ui/loading'
import type { ProposalStage, ProposalSummary } from '@/types/proposal'

import { ProposalClothReveal } from './ProposalClothReveal'
import { STAGE_ORDER, STAGE_ZH, displayTitle, groupLabel, timeLabel } from './proposalDisplay'

function StageProgress({ stage }: { stage: ProposalStage }) {
  const idx = STAGE_ORDER.indexOf(stage)
  return (
    <span className="mo-pr-tl-progress" aria-label={`进度 ${idx + 1}/5`}>
      {STAGE_ORDER.map((s, i) => (
        <i key={s} className={i <= idx ? `is-on is-stage-${s}` : ''} />
      ))}
    </span>
  )
}

export function ProposalHistoryView() {
  const list = useProposals()
  const navigate = useNavigate()
  const [q, setQ] = useState('')
  const items = useMemo(() => {
    const rows = [...(list.data ?? [])]
    rows.sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)))
    const needle = q.trim().toLowerCase()
    if (!needle) return rows
    return rows.filter((p) =>
      `${displayTitle(p)} ${p.seed} ${p.direction ?? ''} ${STAGE_ZH[p.stage]}`.toLowerCase().includes(needle),
    )
  }, [list.data, q])
  const groups = useMemo(() => {
    const out: { label: string; rows: ProposalSummary[] }[] = []
    for (const p of items) {
      const label = groupLabel(p.updated_at)
      const last = out[out.length - 1]
      if (last && last.label === label) last.rows.push(p)
      else out.push({ label, rows: [p] })
    }
    return out
  }, [items])
  const open = (p: ProposalSummary) => navigate(routePaths.agent.conversation(p.conversation_id))

  return (
    <ProposalClothReveal>
      <div className="mo-pr-history">
        <div className="mo-pr-history-glow" aria-hidden="true" />
        <header className="mo-pr-history-bar">
          <Link to={routePaths.proposals()} className="mo-pr-history-back" aria-label="返回">
            <ArrowLeft aria-hidden="true" />
          </Link>
          <h1>开题时间线</h1>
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
        <main className="mo-pr-tl" aria-label="开题列表">
          {list.isLoading ? <LoaderBlock /> : null}
          {!list.isLoading && items.length === 0 ? (
            <div className="mo-pr-tl-empty">
              <History aria-hidden="true" />
              <p>{q ? '没有匹配的开题' : '还没有开题'}</p>
              <span>{q ? '换个关键词试试。' : '从开题首页写下一个想法，就会出现在这里。'}</span>
              {!q ? <Link to={routePaths.proposals()}>去开题</Link> : null}
            </div>
          ) : null}
          {groups.map((g) => (
            <section key={g.label} className="mo-pr-tl-group" aria-label={g.label}>
              <h2>{g.label}</h2>
              <ul>
                {g.rows.map((p) => (
                  <li key={p.id} className={`is-stage-${p.stage}`}>
                    <button
                      type="button"
                      className={`mo-pr-tl-card is-stage-${p.stage}`}
                      data-stage={p.stage}
                      title={displayTitle(p)}
                      onClick={() => open(p)}
                    >
                      <span className="mo-pr-tl-title">{displayTitle(p)}</span>
                      <span className="mo-pr-tl-meta">
                        <span className={`mo-pr-tag is-stage-${p.stage}`}>{STAGE_ZH[p.stage]}</span>
                        <StageProgress stage={p.stage} />
                      </span>
                      <time className="mo-pr-tl-time" dateTime={p.updated_at}>
                        {timeLabel(p.updated_at)}
                      </time>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </main>
      </div>
    </ProposalClothReveal>
  )
}
