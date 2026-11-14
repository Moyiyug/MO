import { useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ArrowRight, ArrowUpRight, Rocket, BookOpen, Sparkles } from 'lucide-react'
import proposalOrbit from '@/assets/art/proposal-orbit.png'
import { useCreateProposal, useProposals } from '@/api/proposals'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'
import { useFocusNewEntry } from '@/app/navigationContext'
import { routePaths } from '@/app/routePaths'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { notebookWriteUnconfirmed } from '@/features/notebook/notebookWrites'
import type { ProposalDepth, ProposalSummary } from '@/types/proposal'

import { ProposalCard } from './ProposalCard'
import { RECENT_N } from './proposalDisplay'

const examples = [
  { label: '小模型 × 检索增强', prompt: '小模型靠检索能否追上大模型的问答效果？' },
  { label: '有限算力 × 向量索引', prompt: '有限算力下，如何比较不同的向量索引？' },
]

const depthOptions = [
  { value: 'fast', label: '快速', description: '先缩小范围，确定一个可研究的问题。' },
  { value: 'deep', label: '深入', description: '多比较几种方向，逐项质询关键假设。' },
] as const

export function ProposalListView() {
  const list = useProposals()
  const create = useCreateProposal()
  const navigate = useNavigate()
  const { hash } = useLocation()
  useFocusNewEntry(hash, 'proposal-seed')
  const composing = useRef(false)
  const editor = useRef<HTMLTextAreaElement>(null)
  const submitting = useRef(false)
  const [seed, setSeed] = useState('')
  const [depth, setDepth] = useState<ProposalDepth>('fast')
  const [error, setError] = useState<string | null>(null)
  const [unconfirmed, setUnconfirmed] = useState<{
    seed: string; depth: ProposalDepth; before: string[]; state: 'unchecked' | 'checking' | 'failed' | 'checked'; candidates?: ProposalSummary[];
  } | null>(null)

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
    if (!trimmedSeed || submitting.current || create.isPending ||
      (unconfirmed && (unconfirmed.state !== 'checked' || unconfirmed.candidates?.length))) return
    submitting.current = true
    setError(null)
    const before = sorted.map(proposal => proposal.id)
    setUnconfirmed(null)
    try {
      const view = await create.mutateAsync({ seed: trimmedSeed, depth })
      if (!view?.conversation_id) {
        setUnconfirmed({ seed: trimmedSeed, depth, before, state: 'unchecked' })
        return
      }
      navigate(routePaths.proposal(view.conversation_id), { state: { returnToPreviousEntry: true } })
    } catch (e) {
      if (notebookWriteUnconfirmed(e)) setUnconfirmed({ seed: trimmedSeed, depth, before, state: 'unchecked' })
      else setError('没能创建开题。想法已保留，请重试。')
    } finally {
      submitting.current = false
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
        && p.depth === unconfirmed.depth && p.seed === Array.from(unconfirmed.seed).slice(0, 200).join(''))
      setUnconfirmed({ ...unconfirmed, state: 'checked', candidates })
    } catch {
      setUnconfirmed({ ...unconfirmed, state: 'failed' })
    }
  }
  const awaitingRead = unconfirmed && unconfirmed.state !== 'checked'

  return (
    <div className="mo-pr-gemini m3-proposal-studio">
      <section className="mo-pr-gemini-main">
        <header className="mo-pr-gemini-hero">
          <div className="m3-proposal-intro">
            <span className="m3-proposal-eyebrow"><Sparkles size={15} aria-hidden="true" /> 研究灵感工作室</span>
            <h1 className="m3-page-title" aria-label="把一个想法，变成研究方向">把一个想法，<br /><span>变成研究方向</span></h1>
            <p>从一个还不确定的问题，开始一场有方向的探索。</p>
          </div>
          <div className="m3-proposal-art-stage" aria-hidden="true"><img className="m3-proposal-art" src={proposalOrbit} alt="" width={360} height={270} /><span className="m3-proposal-art-caption">好奇 · 探索 · 发现</span></div>
        </header>

        <section className="mo-pr-gemini-prompt" aria-label="新建开题">
          <div className="m3-proposal-writing">
          <div className="m3-proposal-writing-head"><label className="m3-proposal-input-label" htmlFor="proposal-seed">写下你的研究想法</label><span>{seed.length > 0 ? `${seed.length} / 2000` : '不必完整，一句话也可以'}</span></div>
          <textarea
            ref={editor}
            id="proposal-seed"
            rows={3}
            maxLength={2000}
            aria-label="研究想法"
            onCompositionStart={() => { composing.current = true }}
            onCompositionEnd={() => { composing.current = false }}
            value={seed}
            placeholder="我想研究……"
            onChange={(e) => setSeed(e.target.value)}
            onKeyDown={(e) => {
              if (shouldSubmitOnEnter(e, composing.current)) {
                e.preventDefault()
                void start()
              }
            }}
          />
          <div className="mo-pr-examples" role="group" aria-label="研究想法示例">
            {examples.map(example => (
              <button key={example.prompt} type="button" className="m3-btn m3-btn--outlined" onClick={() => {
                setSeed(example.prompt)
                editor.current?.focus()
              }}>{example.label}<ArrowUpRight size={14} aria-hidden="true" /></button>
            ))}
          </div>
          </div>
          <div className="mo-pr-gemini-prompt-bar">
            <fieldset className="mo-pr-depth-options">
              <legend>开题深度</legend>
              {depthOptions.map(option => (
                <label key={option.value} className="mo-pr-radio">
                  <input type="radio" name="proposal-depth" value={option.value} checked={depth === option.value}
                    aria-label={option.label} aria-describedby={`proposal-depth-${option.value}`} onChange={() => setDepth(option.value)} />
                  <span className="m3-proposal-mode-emblem">{option.value === 'fast' ? <Rocket className="m3-proposal-depth-icon" aria-hidden="true" /> : <BookOpen className="m3-proposal-depth-icon" aria-hidden="true" />}</span>
                  <span><strong>{option.value === 'fast' ? '快速探索' : '深入讨论'}</strong><span id={`proposal-depth-${option.value}`}>{option.description}</span></span>
                </label>
              ))}
            </fieldset>
            <button
              type="button"
              className="m3-btn m3-btn--filled"
              disabled={create.isPending || !seed.trim() || Boolean(awaitingRead || unconfirmed?.candidates?.length)}
              onClick={() => void start()}
            >
              开始开题
              <ArrowRight aria-hidden="true" />
            </button>
          </div>
          {error ? <ActionFeedback state="submit-error" description={error} /> : null}
          {create.isPending ? <ActionFeedback state="pending" title="正在创建开题" /> : null}
          {unconfirmed ? <ActionFeedback state="unknown" description={unconfirmed.state === 'failed'
            ? '开题列表读取失败，想法已保留。'
            : unconfirmed.state === 'checked'
              ? unconfirmed.candidates?.length ? '发现可能对应的开题。请先打开记录核对。' : '列表暂未找到可能对应的开题。你可以继续核对，或明确重新提交。'
              : '暂时无法确认开题是否已创建。想法已保留。'}
            action={<button type="button" className="m3-btn m3-btn--outlined" disabled={unconfirmed.state === 'checking'}
              onClick={() => void reconcile()}>核对开题列表</button>} /> : null}
          {unconfirmed?.candidates?.map(candidate => <button key={candidate.id} type="button" className="m3-btn m3-btn--text"
            onClick={() => openProposal(candidate)}>{candidate.title}</button>)}
        </section>

        <section className="mo-pr-gemini-recent" aria-label="最近开题">
          {list.isLoading ? <ActionFeedback state="loading" title="正在读取开题记录" /> : null}
          {list.isError ? (
            <ActionFeedback state={list.data ? 'stale' : 'read-error'} description={list.data ? '仍显示上次读取的开题。' : '开题列表暂时无法加载。'}
              action={<button type="button" className="m3-btn m3-btn--outlined" disabled={list.isFetching} onClick={() => void list.refetch()}>重试</button>} />
          ) : null}
          {!list.isLoading && !list.isError && recent.length === 0 ? (
            <p className="mo-pr-gemini-muted">还没有开题。在上方写下想法即可开始。</p>
          ) : null}
          {recent.length > 0 ? (
            <>
              <div className="mo-pr-gemini-recent-label">
                <h2>继续开题</h2>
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
