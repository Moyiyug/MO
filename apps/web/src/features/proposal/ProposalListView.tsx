import { useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ArrowRight } from 'lucide-react'

import { useCreateProposal, useProposals } from '@/api/proposals'
import { notebookErrorText } from '@/api/notebooks'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'
import { useFocusNewEntry } from '@/app/navigationContext'
import { routePaths } from '@/app/routePaths'
import { MoMark } from '@/components/brand/MoLogo'
import { LoaderBlock } from '@/components/ui/loading'
import type { ProposalDepth, ProposalSummary } from '@/types/proposal'

import { ProposalCard } from './ProposalCard'
import { RECENT_N } from './proposalDisplay'

/**
 * 开题 hub — Gemini homepage feel.
 * Centered greeting + soft prompt + depth chips + CTA; float recent cards below;
 * full list via「展开全部」→ /proposals/history (Task 3 wires the route).
 */
export function ProposalListView() {
  const list = useProposals()
  const create = useCreateProposal()
  const navigate = useNavigate()
  const { hash } = useLocation()
  useFocusNewEntry(hash, 'proposal-seed')
  const composing = useRef(false)
  const submitting = useRef(false)
  const [seed, setSeed] = useState('')
  const [depth, setDepth] = useState<ProposalDepth>('fast')
  const [error, setError] = useState<string | null>(null)

  const sorted = useMemo(() => {
    const rows = [...(list.data ?? [])]
    rows.sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)))
    return rows
  }, [list.data])

  const recent = sorted.slice(0, RECENT_N)

  const openProposal = (p: ProposalSummary) => {
    navigate(routePaths.proposal(p.conversation_id), { state: { returnToPreviousEntry: true } })
  }

  const start = async () => {
    const trimmedSeed = seed.trim()
    if (!trimmedSeed || submitting.current || create.isPending) return
    submitting.current = true
    setError(null)
    try {
      const view = await create.mutateAsync({ seed: trimmedSeed, depth })
      setSeed('')
      navigate(routePaths.proposal(view.conversation_id), { state: { returnToPreviousEntry: true } })
    } catch (e) {
      setError(notebookErrorText(e, '没能创建开题，请重试。'))
    } finally {
      submitting.current = false
    }
  }

  return (
    <div className="mo-pr-gemini">
      <section className="mo-pr-gemini-main">
        <header className="mo-pr-gemini-hero">
          <span className="mo-pr-gemini-mark">
            <MoMark title="MO" />
          </span>
          <h1>你想研究什么？</h1>
          <p>一句话就行，可以很模糊。导师会带你从想法走到可执行的研究任务。</p>
        </header>

        <section className="mo-pr-gemini-prompt" aria-label="新建开题">
          <textarea
            id="proposal-seed"
            rows={3}
            aria-label="研究想法"
            onCompositionStart={() => { composing.current = true }}
            onCompositionEnd={() => { composing.current = false }}
            value={seed}
            placeholder="例如：小模型靠检索能否追上大模型的问答效果"
            onChange={(e) => setSeed(e.target.value)}
            onKeyDown={(e) => {
              if (shouldSubmitOnEnter(e, composing.current)) {
                e.preventDefault()
                void start()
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
          {list.isError ? (
            <p role="alert" className="ui-callout ui-callout--danger">
              开题列表暂时无法加载。
            </p>
          ) : null}
          {!list.isLoading && !list.isError && recent.length === 0 ? (
            <p className="mo-pr-gemini-muted">还没有开题。在上方写下想法即可开始。</p>
          ) : null}
          {recent.length > 0 ? (
            <>
              <div className="mo-pr-gemini-recent-label">
                <span>最近</span>
                <button type="button" onClick={() => navigate(routePaths.proposalsHistory())}>
                  {sorted.length > RECENT_N ? `展开全部（${sorted.length}）` : '全部历史'}
                </button>
              </div>
              <ul className="mo-pr-gemini-recent-list">
                {recent.map((p) => (
                  <li key={p.id}>
                    <ProposalCard proposal={p} variant="float" onOpen={openProposal} />
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </section>
      </section>
    </div>
  )
}
