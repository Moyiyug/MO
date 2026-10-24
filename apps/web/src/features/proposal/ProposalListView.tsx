import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Clock3, Compass, Search, X } from 'lucide-react'

import { useCreateProposal, useProposals } from '@/api/proposals'
import { notebookErrorText } from '@/api/notebooks'
import { routePaths } from '@/app/routePaths'
import { LoaderBlock } from '@/components/ui/loading'
import { relativeTime } from '@/features/notebook/notebookText'
import type { ProposalDepth, ProposalStage, ProposalSummary } from '@/types/proposal'

const STAGE_ZH = { intake: '起点', landscape: '全景', converge: '收敛', vet: '质询', contract: '契约' } as const
const RECENT_N = 4

function displayTitle(p: ProposalSummary): string {
  const t = (p.title || '').trim()
  if (t && !t.startsWith('开题：') && !t.startsWith('开题:')) return t
  const seed = (p.seed || '').trim()
  if (seed) return seed.length > 42 ? `${seed.slice(0, 42)}…` : seed
  return t || '未命名开题'
}

/**
 * 开题 hub — Gemini homepage feel.
 * Centered greeting + soft prompt + depth chips + CTA; a few recent rows below;
 * full history behind top-right「历史」popover (searchable).
 */
export function ProposalListView() {
  const list = useProposals()
  const create = useCreateProposal()
  const navigate = useNavigate()
  const [seed, setSeed] = useState('')
  const [depth, setDepth] = useState<ProposalDepth>('fast')
  const [error, setError] = useState<string | null>(null)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [historyQuery, setHistoryQuery] = useState('')
  const historyPanel = useRef<HTMLDivElement>(null)
  const historyBtn = useRef<HTMLButtonElement>(null)

  const sorted = useMemo(() => {
    const rows = [...(list.data ?? [])]
    rows.sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)))
    return rows
  }, [list.data])

  const recent = sorted.slice(0, RECENT_N)

  const historyItems = useMemo(() => {
    const q = historyQuery.trim().toLowerCase()
    if (!q) return sorted
    return sorted.filter((p) => {
      const hay = `${p.title} ${p.seed} ${p.direction ?? ''} ${STAGE_ZH[p.stage]}`.toLowerCase()
      return hay.includes(q)
    })
  }, [sorted, historyQuery])

  useEffect(() => {
    if (!historyOpen) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setHistoryOpen(false)
    }
    const onPointer = (e: MouseEvent) => {
      const t = e.target as Node
      if (historyPanel.current?.contains(t) || historyBtn.current?.contains(t)) return
      setHistoryOpen(false)
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('mousedown', onPointer)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', onPointer)
    }
  }, [historyOpen])

  const openProposal = (p: ProposalSummary) => {
    setHistoryOpen(false)
    navigate(routePaths.agent.conversation(p.conversation_id))
  }

  const start = async () => {
    setError(null)
    try {
      const view = await create.mutateAsync({ seed: seed.trim(), depth })
      setSeed('')
      navigate(routePaths.agent.conversation(view.conversation_id))
    } catch (e) {
      setError(notebookErrorText(e, '没能创建开题，请重试。'))
    }
  }

  return (
    <div className="mo-pr-gemini">
      <div className="mo-pr-gemini-top">
        <button
          ref={historyBtn}
          type="button"
          className="mo-pr-gemini-history-btn"
          aria-expanded={historyOpen}
          aria-controls="proposal-history-panel"
          onClick={() => setHistoryOpen((v) => !v)}
        >
          <Clock3 aria-hidden="true" />
          历史
        </button>
        {historyOpen ? (
          <div
            ref={historyPanel}
            id="proposal-history-panel"
            className="mo-pr-gemini-history"
            role="dialog"
            aria-label="开题历史"
          >
            <header className="mo-pr-gemini-history-head">
              <strong>历史开题</strong>
              <button type="button" className="mo-pr-gemini-icon-btn" aria-label="关闭历史" onClick={() => setHistoryOpen(false)}>
                <X aria-hidden="true" />
              </button>
            </header>
            <label className="mo-pr-gemini-history-search">
              <Search aria-hidden="true" />
              <input
                autoFocus
                aria-label="搜索历史开题"
                placeholder="搜索标题或想法"
                value={historyQuery}
                onChange={(e) => setHistoryQuery(e.target.value)}
              />
            </label>
            <div className="mo-pr-gemini-history-body">
              {list.isLoading ? <LoaderBlock /> : null}
              {!list.isLoading && historyItems.length === 0 ? (
                <p className="mo-pr-gemini-muted">{historyQuery ? '没有匹配的开题。' : '还没有历史开题。'}</p>
              ) : null}
              <ul>
                {historyItems.map((p) => (
                  <li key={p.id}>
                    <button type="button" onClick={() => openProposal(p)}>
                      <span>
                        <strong>{displayTitle(p)}</strong>
                        <small>{p.seed && p.seed !== displayTitle(p) ? p.seed : (p.direction || '未填写想法')}</small>
                      </span>
                      <em>
                        <span className="mo-pr-tag">{STAGE_ZH[p.stage as ProposalStage]}</span>
                        <time>{relativeTime(p.updated_at)}</time>
                      </em>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        ) : null}
      </div>

      <main className="mo-pr-gemini-main">
        <header className="mo-pr-gemini-hero">
          <span className="mo-pr-gemini-mark" aria-hidden="true"><Compass /></span>
          <h1>你想研究什么？</h1>
          <p>一句话就行，可以很模糊。导师会带你从想法走到可执行的研究任务。</p>
        </header>

        <section className="mo-pr-gemini-prompt" aria-label="新建开题">
          <textarea
            id="proposal-seed"
            rows={3}
            value={seed}
            placeholder="例如：小模型靠检索能否追上大模型的问答效果"
            onChange={(e) => setSeed(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                if (!create.isPending) void start()
              }
            }}
          />
          <div className="mo-pr-gemini-prompt-bar">
            <div className="mo-pr-gemini-chips" role="radiogroup" aria-label="深度档位">
              <button
                type="button"
                role="radio"
                aria-checked={depth === 'fast'}
                className={depth === 'fast' ? 'is-on' : ''}
                onClick={() => setDepth('fast')}
              >
                快速 · 约 8 轮
              </button>
              <button
                type="button"
                role="radio"
                aria-checked={depth === 'deep'}
                className={depth === 'deep' ? 'is-on' : ''}
                onClick={() => setDepth('deep')}
              >
                深入 · 约 16 轮
              </button>
            </div>
            <button
              type="button"
              className="mo-pr-gemini-go"
              disabled={create.isPending}
              onClick={() => void start()}
            >
              开始开题
              <ArrowRight aria-hidden="true" />
            </button>
          </div>
          {error ? <p role="alert" className="mo-pr-error">{error}</p> : null}
        </section>

        <section className="mo-pr-gemini-recent" aria-label="最近开题">
          {list.isLoading ? <LoaderBlock /> : null}
          {list.isError ? <p role="alert" className="ui-callout ui-callout--danger">开题列表暂时无法加载。</p> : null}
          {!list.isLoading && !list.isError && recent.length === 0 ? (
            <p className="mo-pr-gemini-muted">还没有开题。在上方写下想法即可开始。</p>
          ) : null}
          {recent.length > 0 ? (
            <>
              <div className="mo-pr-gemini-recent-label">
                <span>最近</span>
                {sorted.length > RECENT_N ? (
                  <button type="button" onClick={() => setHistoryOpen(true)}>查看全部（{sorted.length}）</button>
                ) : null}
              </div>
              <ul className="mo-pr-gemini-recent-list">
                {recent.map((p) => (
                  <li key={p.id}>
                    <button type="button" onClick={() => openProposal(p)}>
                      <strong>{displayTitle(p)}</strong>
                      <span className="mo-pr-tag">{STAGE_ZH[p.stage]}</span>
                      <small>{relativeTime(p.updated_at)}</small>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </section>
      </main>
    </div>
  )
}
