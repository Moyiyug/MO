import { useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ArrowRight, BookOpen, History, ListChecks, MessagesSquare, Rocket } from 'lucide-react'
import researchArt from '@/assets/art/research-workspace.webp'
import { useCreateProposal, useProposals } from '@/api/proposals'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'
import { useFocusNewEntry } from '@/app/navigationContext'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { notebookWriteUnconfirmed } from '@/features/notebook/notebookWrites'
import { useAgentUiStore } from '@/stores/agentUiStore'
import type { ProposalDepth, ProposalMode, ProposalSummary } from '@/types/proposal'

import '@/styles/research-workspace.css'

import { ProposalCard } from './ProposalCard'
import { RECENT_N } from './proposalDisplay'

const depthOptions = [
  { value: 'fast', label: '快速', description: '先缩小范围，确定一个可研究的问题。' },
  { value: 'deep', label: '深入', description: '多比较几种方向，逐项质询关键假设。' },
] as const
const entryDraft = 'proposal-entry'

export function ProposalListView() {
  const list = useProposals()
  const create = useCreateProposal()
  const navigate = useNavigate()
  const { hash } = useLocation()
  useFocusNewEntry(hash, 'proposal-seed')
  const composing = useRef(false)
  const submitting = useRef(false)
  const seed = useAgentUiStore(state => state.drafts[entryDraft] ?? '')
  const setSeed = (text: string) => useAgentUiStore.getState().setDraft(entryDraft, text)
  const [depth, setDepth] = useState<ProposalDepth>('fast')
  const [guided, setGuided] = useState(false)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [unconfirmed, setUnconfirmed] = useState<{
    seed: string; depth: ProposalDepth; mode: ProposalMode; before: string[]; state: 'unchecked' | 'checking' | 'failed' | 'checked'; candidates?: ProposalSummary[];
  } | null>(null)

  const sorted = useMemo(() => {
    const rows = [...(list.data ?? [])]
    rows.sort((a, b) => String(b.updated_at).localeCompare(String(a.updated_at)))
    return rows
  }, [list.data])

  const recent = sorted.slice(0, RECENT_N)

  function openProposal(conversationId: string) {
    navigate(routePaths.proposal(conversationId), { state: { returnToPreviousEntry: true } })
  }

  function clearSubmittedSeed(submittedSeed: string) {
    const ui = useAgentUiStore.getState()
    if (ui.drafts[entryDraft]?.trim() === submittedSeed) ui.clearDraft(entryDraft)
  }

  const start = async () => {
    const trimmedSeed = seed.trim()
    if (!trimmedSeed || submitting.current || create.isPending ||
      (unconfirmed && (unconfirmed.state !== 'checked' || unconfirmed.candidates?.length))) return
    submitting.current = true
    setStarting(true)
    setError(null)
    const before = sorted.map(proposal => proposal.id)
    const mode: ProposalMode = guided ? 'guided' : 'discussion'
    setUnconfirmed(null)
    try {
      const view = await create.mutateAsync({ seed: trimmedSeed, depth, mode })
      if (!view?.conversation_id) {
        setUnconfirmed({ seed: trimmedSeed, depth, mode, before, state: 'unchecked' })
        return
      }
      clearSubmittedSeed(trimmedSeed)
      openProposal(view.conversation_id)
    } catch (e) {
      if (notebookWriteUnconfirmed(e)) setUnconfirmed({ seed: trimmedSeed, depth, mode, before, state: 'unchecked' })
      else setError('没能创建开题。想法已保留，请重试。')
    } finally {
      submitting.current = false
      setStarting(false)
    }
  }

  const reconcile = async () => {
    if (!unconfirmed || unconfirmed.state === 'checking') return
    setUnconfirmed({ ...unconfirmed, state: 'checking' })
    try {
      const latest = await list.refetch({ cancelRefetch: true, throwOnError: true })
      if (!latest.data) throw new Error('Missing proposal list')
      // The list exposes a truncated seed and carries no request identity. Offer candidates for the user to inspect.
      const candidates = latest.data.filter(p => !unconfirmed.before.includes(p.id)
        && p.depth === unconfirmed.depth && (!p.mode || p.mode === unconfirmed.mode) && p.seed === Array.from(unconfirmed.seed).slice(0, 200).join(''))
      setUnconfirmed({ ...unconfirmed, state: 'checked', candidates })
    } catch {
      setUnconfirmed({ ...unconfirmed, state: 'failed' })
    }
  }
  const awaitingRead = unconfirmed && unconfirmed.state !== 'checked'
  const locked = starting || Boolean(awaitingRead || unconfirmed?.candidates?.length)

  return (
    <div className="mo-pr-gemini m3-proposal-studio ir-entry">
      <section className="mo-pr-gemini-main">
        <header className="ir-entry-hero" style={{ backgroundImage: `url(${researchArt})` }}>
          <div className="ir-entry-intro">
            <h1 className="m3-page-title">开题工作台</h1>
            <p>带着问题开始讨论，想清楚该验证什么，再动手做实验。</p>
          </div>
        </header>

        <section className="mo-pr-gemini-prompt" aria-label="新建开题">
          <div className="m3-proposal-writing">
            <div className="ir-entry-modes" role="group" aria-label="开题方式">
              <button type="button" aria-pressed={!guided} onClick={() => setGuided(false)}><MessagesSquare size={16} aria-hidden="true" /> 自由讨论</button>
              <button type="button" aria-pressed={guided} onClick={() => setGuided(true)}><ListChecks size={16} aria-hidden="true" /> 分步开题</button>
            </div>
            <div className="m3-proposal-writing-head"><label className="m3-proposal-input-label" htmlFor="proposal-seed">你想研究什么？</label><span>{seed.length ? `${seed.length} / 2000` : ''}</span></div>
            <textarea
              id="proposal-seed"
              rows={3}
              maxLength={2000}
              aria-label="研究想法"
              onCompositionStart={() => { composing.current = true }}
              onCompositionEnd={() => { composing.current = false }}
              value={seed}
              onChange={(e) => setSeed(e.target.value)}
              onKeyDown={(e) => {
                if (shouldSubmitOnEnter(e, composing.current)) {
                  e.preventDefault()
                  void start()
                }
              }}
            />
          </div>
          <div className="mo-pr-gemini-prompt-bar">
            {guided ? <fieldset className="mo-pr-depth-options">
              <legend>开题深度</legend>
              {depthOptions.map(option => (
                <label key={option.value} className="mo-pr-radio">
                  <input type="radio" name="proposal-depth" value={option.value} checked={depth === option.value}
                    aria-label={option.label} aria-describedby={`proposal-depth-${option.value}`} onChange={() => setDepth(option.value)} />
                  <span className="m3-proposal-mode-emblem">{option.value === 'fast' ? <Rocket className="m3-proposal-depth-icon" aria-hidden="true" /> : <BookOpen className="m3-proposal-depth-icon" aria-hidden="true" />}</span>
                  <span><strong>{option.value === 'fast' ? '快速探索' : '深入讨论'}</strong><span id={`proposal-depth-${option.value}`}>{option.description}</span></span>
                </label>
              ))}
            </fieldset> : null}
            <button
              type="button"
              className="m3-btn m3-btn--filled"
              disabled={locked || !seed.trim()}
              onClick={() => void start()}
            >
              开始开题
              <ArrowRight aria-hidden="true" />
            </button>
          </div>
          {error ? <ActionFeedback state="submit-error" description={error} /> : null}
          {starting ? <ActionFeedback state="pending" title="正在创建开题" /> : null}
          {unconfirmed ? <ActionFeedback state="unknown" description={unconfirmed.state === 'failed'
            ? '开题列表读取失败，想法已保留。'
            : unconfirmed.state === 'checked'
              ? unconfirmed.candidates?.length ? '发现可能对应的开题。请先打开记录核对。' : '列表暂未找到可能对应的开题。你可以继续核对，或明确重新提交。'
              : '暂时无法确认开题是否已创建。想法已保留。'}
            action={<button type="button" className="m3-btn m3-btn--outlined" disabled={unconfirmed.state === 'checking'}
              onClick={() => void reconcile()}>核对开题列表</button>} /> : null}
          {unconfirmed?.candidates?.map(candidate => <button key={candidate.id} type="button" className="m3-btn m3-btn--text" disabled={starting}
            onClick={() => {
              clearSubmittedSeed(unconfirmed.seed)
              openProposal(candidate.conversation_id)
            }}>{candidate.title}</button>)}
        </section>

        <section className="mo-pr-gemini-recent" aria-label="最近开题">
          <div className="mo-pr-gemini-recent-label">
            <h2>继续开题</h2>
            <button type="button" className="m3-btn m3-btn--text" onClick={() => navigate(routePaths.proposalsHistory())}>
              <History size={16} aria-hidden="true" /> {sorted.length > RECENT_N ? `展开全部（${sorted.length}）` : '全部历史'}
            </button>
          </div>
          {list.isLoading ? <ActionFeedback state="loading" title="正在读取开题记录" /> : null}
          {list.isError ? (
            <ActionFeedback state={list.data ? 'stale' : 'read-error'} description={list.data ? '仍显示上次读取的开题。' : '开题列表暂时无法加载。'}
              action={<button type="button" className="m3-btn m3-btn--outlined" disabled={list.isFetching} onClick={() => void list.refetch()}>重试</button>} />
          ) : null}
          {!list.isLoading && !list.isError && recent.length === 0 ? (
            <p className="mo-pr-gemini-muted">还没有开题。在上方写下想法即可开始。</p>
          ) : null}
          {recent.length > 0 ? <ul className="mo-pr-gemini-recent-list">
            {recent.map(p => <li key={p.id}><ProposalCard proposal={p} variant="float" onOpen={proposal => openProposal(proposal.conversation_id)} /></li>)}
          </ul> : null}
        </section>
      </section>
    </div>
  )
}
