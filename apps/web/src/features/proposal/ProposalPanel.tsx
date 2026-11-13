import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowRight, BookOpen, CheckCircle2, ExternalLink, FileSignature, GraduationCap, ListChecks, Map as MapIcon, Radar, Sparkles, Undo2 } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'

import { useProposalAction, useProposalActionPending, useReadCurrentProposal, type ProposalAction } from '@/api/proposals'
import { notebookKeys } from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { ExperimentReviewPanel } from '@/components/ExperimentReviewPanel'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { notebookWriteUnconfirmed } from '@/features/notebook/notebookWrites'
import type { ExperimentDesign } from '@/types/experimentDesign'
import type { CheckpointResult, LandscapeLabel, ProposalQuestion, ProposalStage, ProposalView } from '@/types/proposal'

import { KnowledgeMap } from './KnowledgeMap'
import { ContractEditor } from './ContractEditor'
import { stageKickoffStarted } from './stageKickoffs'
import { TaskProposals } from './TaskProposals'
import { useContractEditor } from './useContractEditor'

const STAGE_ORDER: ProposalStage[] = ['intake', 'landscape', 'converge', 'vet', 'contract']

/** Chat texts that kick off the first agent pass for a stage (button + one-shot auto). */
export const SCAN_LANDSCAPE_ASK = '先扫一遍全景'
export const BUILD_MAP_ASK = '帮我画一张这些背景概念的知识地图，每个节点出一道基础检查题。'
export const DRAFT_CONTRACT_ASK = '请根据已有全景起草研究契约：写清研究问题、范围、成功标准和假设。'
export const PROPOSE_DIRECTIONS_ASK = '请提出候选方向，并给每个方向做质询（新颖性、可行性、可证伪性等）。'
export const PROPOSE_TASKS_ASK = '请把研究契约拆成 1–4 个研究任务提议（没有代码就用仅论文）。'

type KickoffKind = 'landscape' | 'landscape-map' | 'converge' | 'vet' | 'contract-draft' | 'contract-tasks'

function kickoffNeeded(view: ProposalView, stage: ProposalStage): KickoffKind | null {
  if (stage === 'landscape') {
    if (!view.landscape.length && !view.scan.length) return 'landscape'
    // After scan/landscape fill: auto-offer map so check questions are reachable.
    if (!(view.knowledge_map?.nodes?.length)) return 'landscape-map'
  }
  if (stage === 'converge' && !(view.contract.research_question || '').trim()) return 'converge'
  if (stage === 'vet' && !view.directions.length) return 'vet'
  if (stage === 'contract') {
    if (!(view.contract.research_question || '').trim()) return 'contract-draft'
    if (!view.task_proposals.length) return 'contract-tasks'
  }
  return null
}

const KICKOFF_ASK: Record<KickoffKind, string> = {
  landscape: SCAN_LANDSCAPE_ASK,
  'landscape-map': BUILD_MAP_ASK,
  converge: DRAFT_CONTRACT_ASK,
  vet: PROPOSE_DIRECTIONS_ASK,
  'contract-draft': DRAFT_CONTRACT_ASK,
  'contract-tasks': PROPOSE_TASKS_ASK,
}
const LABELS: { value: LandscapeLabel; text: string }[] = [
  { value: 'interested', text: '感兴趣' },
  { value: 'irrelevant', text: '不相关' },
  { value: 'confusing', text: '看不懂' },
]
const CRITIQUE_ZH = { novelty: '新颖性', feasibility: '可行性', falsifiability: '可证伪', scope: '范围', contrarian: '反方' } as const
const SEVERITY_ZH = { low: '低', medium: '中', high: '高' } as const
const severityLabel = (s: keyof typeof SEVERITY_ZH) => `质询风险 · ${SEVERITY_ZH[s]}`
const RESOLUTION_ZH = { accepted: '已接受', rebutted: '已反驳', assumption: '记为假设' } as const

type ProposalPanelProps = {
  view: ProposalView
  viewing: ProposalStage
  busy: boolean
  onAsk: (text: string, opts?: { explain?: boolean }) => void
}

function stageNext(view: ProposalView) {
  if (view.frontier?.open) return { text: '回答待确认的问题。', panel: 'left' } as const
  if (view.gate.can_force === false || view.gate.can_derive === false) return {
    text: '核对实验条件后继续。', detail: view.gate.reason, panel: 'right',
  } as const
  if (view.guided_offer?.status === 'pending') return { text: '决定是否先补充背景知识。', panel: 'left' } as const
  if (view.stage === 'contract') {
    if (!view.contract.research_question.trim()) return { text: '起草并保存研究契约。', panel: 'right' } as const
    if (!view.task_proposals.length) return { text: '将契约拆成研究任务。', panel: 'right' } as const
    if (view.task_proposals.some(task => !task.task_id)) return { text: '确认契约，选择要派生的任务。', panel: 'right' } as const
    return { text: '打开已关联任务，查看研究计划。', panel: 'right' } as const
  }
  if (view.gate.ok) return { text: '可以进入下一阶段。', panel: 'left' } as const
  return {
    text: {
      intake: '在讨论中补充动机与约束。',
      landscape: '查看领域全景，标记值得继续的方向。',
      converge: '将范围收敛成一个研究问题。',
      vet: '选择方向并处理待回应的质询。',
    }[view.stage],
    detail: view.gate.reason,
    panel: view.stage === 'intake' ? 'main' : view.stage === 'converge' ? 'right' : 'left',
  } as const
}

export function ProposalCurrentStage({ view, visiblePanels, onOpen }: {
  view: ProposalView
  visiblePanels: readonly string[]
  onOpen: (panel: 'left' | 'main' | 'right') => void
}) {
  const next = stageNext(view)
  const label = view.stages.find(stage => stage.id === view.stage)?.label
  return (
    <section className="mo-pr-current" aria-label="当前开题进度">
      <p><strong>当前阶段 · {label}</strong><span>{next.text}</span>{'detail' in next && next.detail ? <span>{next.detail}</span> : null}</p>
      {!visiblePanels.includes(next.panel) ? <button type="button" className="m3-btn m3-btn--filled" onClick={() => onOpen(next.panel)}>
        {next.panel === 'left' ? '打开当前进度' : next.panel === 'right' ? '打开研究契约' : '返回讨论'}
      </button> : null}
    </section>
  )
}

function useRunProposal(cid: string) {
  const action = useProposalAction(cid)
  const qc = useQueryClient()
  const pending = useProposalActionPending(cid)
  const locked = useRef(false)
  const execute = async (input: ProposalAction) => {
    if (locked.current || pending) return undefined
    locked.current = true
    try {
      const next = await action.mutateAsync(input)
      if (input.type === 'guidedOffer' && input.decision === 'accept') {
        void qc.invalidateQueries({ queryKey: notebookKeys.settings(cid) })
      }
      return next?.conversation_id === cid ? next : undefined
    } finally {
      locked.current = false
    }
  }
  return { execute, pending }
}

export function ProposalProgress({ view, viewing, busy, onAsk, onReturnCurrent }: ProposalPanelProps & {
  onReturnCurrent?: () => void
}) {
  const action = useRunProposal(view.conversation_id)
  const [mapOpen, setMapOpen] = useState(false)
  const mapTrigger = useRef<HTMLElement | null>(null)
  const [error, setError] = useState<'unknown' | 'failed' | null>(null)
  const readCurrent = useReadCurrentProposal(view.conversation_id)
  const [checking, setChecking] = useState(false)
  // A successful read can update the query before the parent renders its new stage.
  // Keep the old stage inert throughout that handoff as well as unknown/read states.
  const [confirmedStage, setConfirmedStage] = useState<ProposalStage | null>(null)
  const [attemptedStage, setAttemptedStage] = useState<ProposalStage | null>(null)
  if (confirmedStage !== null && confirmedStage === view.stage) setConfirmedStage(null)
  const pending = busy || action.pending || error === 'unknown' || checking ||
    (confirmedStage !== null && confirmedStage !== view.stage)
  const run = async (input: ProposalAction) => {
    if (pending) return undefined
    setError(null)
    setAttemptedStage(view.stage)
    setConfirmedStage(null)
    try {
      const next = await action.execute(input)
      if (!next && input.type !== 'checkpoint') setError('unknown')
      return next
    } catch (error) {
      if (input.type === 'checkpoint') throw error
      setError(notebookWriteUnconfirmed(error) ? 'unknown' : 'failed')
      return undefined
    }
  }
  const stageInfo = view.stages.find(stage => stage.id === viewing)
  const isCurrent = viewing === view.stage
  const earlier = STAGE_ORDER.indexOf(viewing) < STAGE_ORDER.indexOf(view.stage)
  const frontier = isCurrent && view.frontier?.open && view.frontier.stage === viewing ? view.frontier : undefined
  const advancing = isCurrent && view.stage !== 'contract'
  const ready = advancing && view.gate.ok && !frontier && view.guided_offer?.status !== 'pending'
  const blocked = advancing && view.gate.can_force === false
  const nodes = view.knowledge_map?.nodes ?? []
  const kickoff = isCurrent ? kickoffNeeded(view, view.stage) : null
  useEffect(() => {
    if (!kickoff || pending || view.frontier?.open || view.gate.can_force === false || view.gate.can_derive === false) return
    const key = `${view.conversation_id}:${kickoff}`
    if (stageKickoffStarted.has(key)) return
    stageKickoffStarted.add(key)
    onAsk(KICKOFF_ASK[kickoff])
  }, [kickoff, pending, view.frontier?.open, view.gate.can_force, view.gate.can_derive, view.conversation_id, onAsk])

  function openMap(trigger: HTMLElement) {
    mapTrigger.current = trigger
    setMapOpen(true)
  }
  return (
    <section className="mo-pr-progress" aria-label="阶段工作">
      <h3 className="m3-section-title">{stageInfo?.label}</h3>
      {error ? <ActionFeedback state={error === 'unknown' ? 'unknown' : 'submit-error'} description={
        error === 'unknown' ? '暂时无法确认操作结果。请先查看当前开题进度。' : '操作没有成功，请核对后重试。'
      } action={error === 'unknown' ? <button type="button" className="m3-btn m3-btn--outlined" disabled={checking} onClick={async () => {
        if (checking) return
        setChecking(true)
        try {
          const current = await readCurrent()
          setConfirmedStage(current.stage)
          setError(null)
        } catch {
          // The cached progress and the unresolved result remain visible.
        } finally {
          setChecking(false)
        }
      }}>核对当前进度</button> : null} /> : null}
      {error === 'unknown' && attemptedStage ? <p className="text-sm text-m3-on-surface-variant">待核对的操作来自{view.stages.find(stage => stage.id === attemptedStage)?.label}阶段。</p> : null}
      {isCurrent ? <GuidedOfferCard view={view} busy={pending} mainAction={!frontier}
        onResolve={decision => void run({ type: 'guidedOffer', decision })} /> : null}
      {!isCurrent ? (
        <div className="mo-pr-banner">
          <span>{stageInfo?.state === 'stale' ? '上游有修改，内容待更新。' : stageInfo?.state === 'done' ? '这是已完成阶段的记录。' : '这一阶段还未开始。'}</span>
          {onReturnCurrent ? <button type="button" className="m3-btn m3-btn--text" onClick={onReturnCurrent}>查看当前阶段</button> : null}
          {earlier ? <button type="button" className="m3-btn m3-btn--outlined" disabled={pending} onClick={async () => {
            if (await run({ type: 'back', stage: viewing })) onReturnCurrent?.()
          }}><Undo2 aria-hidden="true" />回到这一步修改</button> : null}
        </div>
      ) : null}
      {frontier ? <FrontierCards key={`${frontier.stage}-${frontier.round}`} questions={frontier.questions} busy={pending}
        onSubmit={answers => void run({ type: 'answers', answers })} /> : null}
      {advancing ? (
        <div className="mo-pr-foot">
          <p>{view.gate.ok ? '可以进入下一阶段' : view.gate.reason}</p>
          <button type="button" className={`m3-btn ${ready ? 'm3-btn--filled' : 'm3-btn--outlined'}`}
            disabled={pending || blocked || Boolean(frontier)}
            onClick={() => void run({ type: 'advance', force: !view.gate.ok })}>
            {view.gate.ok || blocked ? '下一阶段' : '跳过，继续'}<ArrowRight aria-hidden="true" />
          </button>
        </div>
      ) : null}
      {viewing === 'intake' ? <IntakeView view={view} /> : null}
      {viewing === 'landscape' ? <LandscapeWall view={view} busy={pending || Boolean(frontier)} isCurrent={isCurrent}
        onAsk={onAsk} onLabel={(itemId, label) => void run({ type: 'label', itemId, label })}
        mainAction={!frontier && !ready && view.guided_offer?.status !== 'pending'} /> : null}
      {viewing === 'landscape' || viewing === 'converge' ? <GapsView view={view} onOpenMap={openMap}
        onAsk={onAsk} busy={pending || !isCurrent || Boolean(frontier)} /> : null}
      {viewing !== 'landscape' && viewing !== 'converge' && nodes.length > 0 ? <button type="button"
        className="m3-btn m3-btn--outlined justify-self-start" onClick={event => openMap(event.currentTarget)}>
        <MapIcon aria-hidden="true" />查看全景（知识地图）
      </button> : null}
      {viewing === 'vet' ? <DirectionsView view={view} busy={pending || Boolean(frontier)} isCurrent={isCurrent} onAsk={onAsk}
        mainAction={!frontier && !ready && view.guided_offer?.status !== 'pending' && !blocked}
        onChoose={directionId => void run({ type: 'choose', directionId })}
        onResolve={(critiqueId, resolution) => void run({ type: 'resolve', critiqueId, resolution })} /> : null}
      {viewing === 'contract' ? <p>研究契约、实验条件和关联任务可在「契约」中查看。</p> : null}
      {view.answered.some(answer => answer.stage === viewing) ? (
        <details className="mo-pr-section">
          <summary>已回答的问题</summary>
          <ul className="mo-pr-answered">
            {view.answered.filter(answer => answer.stage === viewing).map(answer => (
              <li key={answer.id}><span>{answer.question}</span><strong>{answer.answer}</strong>{answer.source === 'default' ? <em>默认值</em> : null}</li>
            ))}
          </ul>
        </details>
      ) : null}
      <Dialog open={mapOpen} onOpenChange={setMapOpen}>
        <DialogContent className="mo-km-dialog" returnFocusRef={mapTrigger}>
          <DialogTitle className="mo-km-title">知识地图 · 基础检查</DialogTitle>
          <DialogDescription className="mo-km-sub">选择概念查看先备知识和检查题。检查可选。</DialogDescription>
          <KnowledgeMap nodes={nodes} edges={view.knowledge_map?.edges} busy={pending || !isCurrent} defaultView="list"
            onAnswer={async (nodeId, choice) => {
              const current = await run({ type: 'checkpoint', nodeId, choice })
              return current?.result as CheckpointResult | undefined
            }}
            onAskAgent={text => { setMapOpen(false); onAsk(text, { explain: true }) }} />
        </DialogContent>
      </Dialog>
    </section>
  )
}
export function ProposalPanel({ view, viewing, busy, onAsk }: ProposalPanelProps) {
  const action = useRunProposal(view.conversation_id)
  const readCurrent = useReadCurrentProposal(view.conversation_id)
  const pending = busy || action.pending
  const frontier = Boolean(view.frontier?.open)
  const editor = useContractEditor(view.contract,
    async fields => (await action.execute({ type: 'contract', fields }))?.contract,
    async () => (await readCurrent()).contract)
  const design = view.experiment_design
  const review = view.experiment_review
  const hasRq = Boolean(view.contract.research_question.trim())
  const checkNeeded = view.gate.can_force === false || view.gate.can_derive === false
  const draftNotice = editor.dirty
    ? '实验设计检查针对服务端已声明的条件与来源。下方未保存文字尚未核对。'
    : review && review.status !== 'conditionally_consistent'
      ? design ? '以下文字可编辑，可能与上方结构化实验条件不同。请先核对待确认的实验条件。' : '以下文字可编辑。实验条件仍待核对。'
      : undefined
  const isFinal = view.stage === 'contract'
  const hasTasks = view.task_proposals.length > 0
  const askReview = !frontier && !editor.dirty && !editor.blocked ? () =>
    onAsk('请核对当前实验设计。根据已有来源修订有冲突或待确认的条件，并写入研究契约。') : undefined
  return (
    <aside className="mo-nb-col mo-pr-panel" aria-label="开题面板">
      <header className="mo-nb-col-head"><h2>研究契约</h2></header>
      <div className="mo-nb-col-body mo-pr-body">
        {design ? <ExperimentDeclarations design={design} /> : null}
        {review || STAGE_ORDER.indexOf(view.stage) >= 2 ? <ExperimentReviewPanel review={review} busy={pending}
          onReview={askReview} bindingDetails emphasizeAction={checkNeeded} /> : null}
        {!hasRq && (view.stage === 'converge' || isFinal) ? <StageKickoffCta testId="draft-contract"
          label="起草研究契约" hint="结合已有资料写出研究问题、范围和成功标准。"
          busy={pending || frontier || editor.dirty || checkNeeded} isCurrent={true} mainAction={!checkNeeded && !frontier && !editor.dirty}
          onAsk={() => onAsk(DRAFT_CONTRACT_ASK)} icon={<FileSignature aria-hidden="true" />} /> : null}
        <ContractEditor contract={view.contract} editor={editor} busy={pending} compact={viewing !== 'contract'}
          draftNotice={draftNotice} mainAction={editor.dirty && !frontier} />
        {isFinal && !hasTasks && hasRq ? <StageKickoffCta testId="propose-tasks" label="拆成研究任务"
          hint="根据保存的契约提出 1–4 个研究任务。"
          busy={pending || editor.dirty || editor.blocked || checkNeeded || frontier} isCurrent={true}
          mainAction={!editor.dirty && !checkNeeded && !frontier}
          onAsk={() => onAsk(PROPOSE_TASKS_ASK)} icon={<ListChecks aria-hidden="true" />} /> : null}
        {hasTasks && (isFinal || view.task_proposals.some(task => task.task_id)) ? <TaskProposals view={view} busy={pending || editor.blocked || frontier}
          dirty={editor.dirty} mainAction={isFinal && !editor.dirty && !checkNeeded && !frontier}
          onDerive={proposalIds => action.execute({ type: 'derive', proposalIds })} readCurrent={readCurrent} /> : null}
        <ContractVersions versions={view.contract_versions} />
      </div>
    </aside>
  )
}

function ContractVersions({ versions }: { versions: ProposalView['contract_versions'] }) {
  if (!versions.length) return null
  return (
    <details className="mo-pr-section mo-pr-versions">
      <summary>冻结版本（{versions.length}）</summary>
      {[...versions].reverse().map(({ version, at, contract }) => (
        <details key={version}>
          <summary>v{version} · <time dateTime={at}>{at.slice(0, 10)}</time></summary>
          {contract ? <>
            <p>{contract.research_question}</p>
            <dl>
              {([
                ['范围', contract.scope], ['纳入标准', contract.inclusion_criteria], ['排除标准', contract.exclusion_criteria],
                ['成功标准', contract.success_criteria], ['必须覆盖', contract.must_cover], ['假设', contract.assumptions], ['未知', contract.unknowns],
              ] as const).filter(([, values]) => values?.length).map(([label, values]) => (
                <div key={label}><dt>{label}</dt><dd><ul>{values.map((value, index) => <li key={index}>{value}</li>)}</ul></dd></div>
              ))}
            </dl>
            {contract.direction ? <p>研究方向 · {contract.direction}</p> : null}
            {contract.experiment_design ? <ExperimentDeclarations design={contract.experiment_design} /> : null}
            {contract.experiment_review ? <ExperimentReviewPanel review={contract.experiment_review} bindingDetails /> : null}
          </> : <p>这个版本的正文不可用。</p>}
        </details>
      ))}
    </details>
  )
}

function FrontierCards({ questions, busy, onSubmit }: { questions: ProposalQuestion[]; busy: boolean; onSubmit: (a: { id: string; answer: string }[]) => void }) {
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [defaulted, setDefaulted] = useState<Record<string, boolean>>({})
  const [seenQuestions, setSeenQuestions] = useState(questions)
  if (seenQuestions !== questions && JSON.stringify(seenQuestions) !== JSON.stringify(questions)) {
    setSeenQuestions(questions)
    setAnswers({})
    setDefaulted({})
  }
  const set = (id: string, v: string, d = false) => { setAnswers((s) => ({ ...s, [id]: v })); setDefaulted((s) => ({ ...s, [id]: d })) }
  return (
    <section className="mo-pr-section mo-pr-frontier" aria-label="待回答问题">
      <h3><Sparkles aria-hidden="true" />Agent 想先确认 {questions.length} 件事</h3>
      {questions.map((q) => (
        <article key={q.id} className="mo-pr-q">
          <p className="mo-pr-q-text">{q.question}</p>
          {q.why ? <p className="mo-pr-q-why">为什么问：{q.why}</p> : null}
          {q.options.length ? (
            <div className="mo-pr-chips" role="radiogroup" aria-label={q.question}>
              {q.options.map((o) => (
                <label key={o} className="mo-pr-radio">
                  <input type="radio" name={`proposal-${q.id}`} checked={answers[q.id] === o && !defaulted[q.id]}
                    disabled={busy} onChange={() => set(q.id, o)} />{o}
                </label>
              ))}
            </div>
          ) : null}
          <input className="mo-pr-input" aria-label={`回答：${q.question}`} placeholder="或者用自己的话回答" value={defaulted[q.id] ? '' : answers[q.id] ?? ''}
            onChange={(e) => set(q.id, e.target.value)} />
          <button type="button" className="m3-btn m3-btn--outlined mo-pr-default" aria-pressed={Boolean(defaulted[q.id])} disabled={busy} onClick={() => set(q.id, '不知道', true)}>
            不知道，用推荐：{q.recommended_answer}
          </button>
        </article>
      ))}
      <button type="button" className="m3-btn m3-btn--filled" disabled={busy}
        onClick={() => onSubmit(questions.map((q) => ({ id: q.id, answer: answers[q.id] ?? '' })))}>
        提交回答
      </button>
      <p className="mo-pr-hint">没填的题会用推荐值，并记为“默认，未确认”的假设。</p>
    </section>
  )
}

function StageKickoffCta({ testId, label, hint, busy, isCurrent, onAsk, icon, mainAction }: {
  testId: string; label: string; hint: string; busy: boolean; isCurrent: boolean
  onAsk: () => void; icon: ReactNode; mainAction?: boolean
}) {
  const can = isCurrent && !busy
  return (
    <div className="mo-pr-empty-cta" role="status">
      <p>{hint}</p>
      <button type="button" className={`m3-btn ${mainAction ? 'm3-btn--filled' : 'm3-btn--outlined'}`} disabled={!can} data-testid={testId} onClick={onAsk}>
        {icon}{label}
      </button>
      {!isCurrent ? <p className="mo-pr-hint">回到当前阶段后才能继续。</p> : null}
    </div>
  )
}

function IntakeView({ view }: { view: ProposalView }) {
  const it = view.intake
  if (!it.motivation) {
    return <p className="mo-pr-empty">在中间的对话里说说你为什么想做这个方向、有什么限制（时间、算力、已有论文/仓库）。</p>
  }
  return (
    <section className="mo-pr-section" aria-label="起点">
      <h3>研究动机</h3>
      <p>{it.motivation}</p>
      {it.constraints?.length ? (<><h4>约束</h4><ul>{it.constraints.map((c) => <li key={c}>{c}</li>)}</ul></>) : null}
      {it.seeds?.length ? (<><h4>已有材料</h4><ul>{it.seeds.map((c) => <li key={c}>{c}</li>)}</ul></>) : null}
    </section>
  )
}

function LandscapeWall({ view, busy, isCurrent, onAsk, onLabel, mainAction }: {
  view: ProposalView; busy: boolean; isCurrent: boolean
  onAsk: (text: string) => void; onLabel: (id: string, l: LandscapeLabel | null) => void
  mainAction: boolean
}) {
  if (!view.landscape.length) {
    return (
      <StageKickoffCta
        testId="scan-landscape"
        label="扫描全景"
        hint="Agent 会先扫描这个领域，再把代表工作按方法族摆在这里。"
        busy={busy} isCurrent={isCurrent}
        mainAction={mainAction}
        onAsk={() => onAsk(SCAN_LANDSCAPE_ASK)}
        icon={<Radar aria-hidden="true" />}
      />
    )
  }
  const families = [...new Set(view.landscape.map((i) => i.family))]
  const scan = Object.fromEntries(view.scan.map((s) => [s.id, s]))
  return (
    <section className="mo-pr-section" aria-label="领域全景">
      <h3>方法族全景 <small>给卡片打标签，Agent 会据此收敛</small></h3>
      {families.map((f) => (
        <div key={f} className="mo-pr-family">
          <h4>{f}</h4>
          <div className="mo-pr-cards">
            {view.landscape.filter((i) => i.family === f).map((i) => (
              <article key={i.id} className={`mo-pr-card ${i.label ? `is-${i.label}` : ''}`}>
                <strong>{i.title}</strong>
                {i.summary ? <p>{i.summary}</p> : null}
                {i.refs.length ? (
                  <ul className="mo-pr-refs">
                    {i.refs.map((r) => scan[r]).filter(Boolean).map((s) => (
                      <li key={s.id}>
                        {s.url ? <a href={s.url} target="_blank" rel="noreferrer">{s.title}<ExternalLink aria-hidden="true" /></a> : s.title}
                        {s.year ? <span> · {s.year}</span> : null}
                        {s.reliability === 'unreliable' ? <span className="mo-pr-tag mo-pr-tag--warn">链接存疑</span> : null}
                      </li>
                    ))}
                  </ul>
                ) : null}
                <div className="mo-pr-chips" role="group" aria-label={`标记 ${i.title}`}>
                  {LABELS.map((l) => (
                    <button key={l.value} type="button" disabled={busy || !isCurrent} aria-pressed={i.label === l.value}
                      className="m3-btn m3-btn--outlined" onClick={() => onLabel(i.id, i.label === l.value ? null : l.value)}>{l.text}</button>
                  ))}
                </div>
              </article>
            ))}
          </div>
        </div>
      ))}
    </section>
  )
}

function GuidedOfferCard({ view, busy, onResolve, mainAction }: {
  view: ProposalView
  busy: boolean
  onResolve: (decision: 'accept' | 'decline') => void
  mainAction: boolean
}) {
  const offer = view.guided_offer
  if (!offer || offer.status !== 'pending') return null
  return (
    <section className="mo-pr-guided-offer" aria-label="引导学习确认" data-testid="guided-offer-card">
      <div className="mo-pr-guided-offer-icon" aria-hidden="true"><GraduationCap /></div>
      <div className="mo-pr-guided-offer-body">
        <strong>{offer.prompt_zh || `检测到基础缺口「${offer.topic}」，是否进入引导学习？`}</strong>
        {offer.reason ? <p>{offer.reason}</p> : <p>进入后按路线一步步补「{offer.topic}」；也可以先留在开题对话里继续问。</p>}
        <div className="mo-pr-guided-offer-actions">
          <button type="button" className={`m3-btn ${mainAction ? 'm3-btn--filled' : 'm3-btn--outlined'}`} disabled={busy} onClick={() => onResolve('accept')}>
            进入引导学习
          </button>
          <button type="button" className="m3-btn m3-btn--text" disabled={busy} onClick={() => onResolve('decline')}>
            先留在开题对话
          </button>
        </div>
      </div>
    </section>
  )
}

function GapsView({ view, onOpenMap, onAsk, busy }: {
  view: ProposalView; onOpenMap: (trigger: HTMLElement) => void; onAsk: (t: string) => void; busy: boolean
}) {
  const nodes = view.knowledge_map?.nodes ?? []
  const hasContext = view.gaps.length || nodes.length || view.landscape.length || view.scan.length
  if (!hasContext) return null
  return (
    <section className="mo-pr-section" aria-label="背景缺口">
      <h3><BookOpen aria-hidden="true" />背景知识</h3>
      {view.gaps.length ? (
        <ul className="mo-pr-gaps">
          {view.gaps.map((g) => <li key={g.id} className={`is-${g.status}`}>{g.concept}<em>{g.status === 'mastered' ? '已掌握' : g.status === 'gap' ? '需补' : '待检查'}</em></li>)}
        </ul>
      ) : (
        <p className="mo-pr-empty-hint">全景已有材料时，可生成知识地图做基础概念检查。</p>
      )}
      {nodes.length ? (
        <button type="button" className="m3-btn m3-btn--outlined" onClick={event => onOpenMap(event.currentTarget)}><MapIcon aria-hidden="true" />查看全景（知识地图）</button>
      ) : (
        <button type="button" className="m3-btn m3-btn--outlined" disabled={busy} data-testid="build-knowledge-map" onClick={() => onAsk(BUILD_MAP_ASK)}>生成知识地图</button>
      )}
    </section>
  )
}

function DirectionsView({ view, busy, isCurrent, onAsk, onChoose, onResolve, mainAction }: {
  view: ProposalView; busy: boolean; isCurrent: boolean
  onAsk: (text: string) => void; onChoose: (id: string) => void
  onResolve: (id: string, r: 'accepted' | 'rebutted' | 'assumption') => void
  mainAction: boolean
}) {
  if (!view.directions.length) {
    return (
      <StageKickoffCta
        testId="propose-directions"
        label="提出候选方向"
        hint={`Agent 会提出 ${view.limits.directions.join('–')} 个候选方向并逐个质询（新颖性、可行性、可证伪性……）。`}
        busy={busy} isCurrent={isCurrent}
        mainAction={mainAction}
        onAsk={() => onAsk(PROPOSE_DIRECTIONS_ASK)}
        icon={<Sparkles aria-hidden="true" />}
      />
    )
  }
  return (
    <section className="mo-pr-section" aria-label="候选方向">
      <h3>候选方向</h3>
      <div className="mo-pr-dirs">
        {view.directions.map((d) => (
          <article key={d.id} className={`mo-pr-dir ${view.chosen_direction === d.id ? 'is-chosen' : ''}`}>
            <header>
              <strong>{d.title}</strong>
              {d.recommended ? <span className="mo-pr-tag">推荐</span> : null}
              {view.chosen_direction === d.id ? <span className="mo-pr-tag is-ok"><CheckCircle2 aria-hidden="true" />已选</span> : null}
            </header>
            {d.summary ? <p>{d.summary}</p> : null}
            {d.research_question ? <p className="mo-pr-rq">研究问题：{d.research_question}</p> : null}
            {d.critiques.length ? (
              <details open={view.chosen_direction === d.id}>
              <summary>查看 {d.critiques.length} 条质询</summary>
              <ul className="mo-pr-crits">
                {d.critiques.map((c) => (
                  <li key={c.id} className={`sev-${c.severity}`}>
                    <span className="mo-pr-crit-kind">{CRITIQUE_ZH[c.kind]} · {severityLabel(c.severity)}</span>
                    <p>{c.text}{c.evidence.length ? <small> 〔{c.evidence.join('、')}〕</small> : null}</p>
                    {c.resolution ? <em>{RESOLUTION_ZH[c.resolution]}</em> : (
                      <div className="mo-pr-chips">
                        {(['accepted', 'rebutted', 'assumption'] as const).map((r) => (
                          <button key={r} type="button" className="m3-btn m3-btn--outlined" disabled={busy || !isCurrent} onClick={() => onResolve(c.id, r)}>{RESOLUTION_ZH[r]}</button>
                        ))}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
              </details>
            ) : null}
            {isCurrent && view.chosen_direction !== d.id ? <button type="button" className="m3-btn m3-btn--outlined" disabled={busy}
              onClick={() => onChoose(d.id)}>选这个方向</button> : null}
          </article>
        ))}
      </div>
    </section>
  )
}

const evaluationGoalLabels = {
  same_corpus_accuracy: '同库准确性',
  corpus_coverage: '候选覆盖',
  other: undefined,
} as const

function ExperimentDeclarations({ design }: { design: ExperimentDesign }) {
  const {
    total_samples: total, held_out_samples: heldOut, disjoint_query_base: disjoint,
    planned_base_sizes: sizes, evaluation_goal: goal, candidate_scope: candidate, truth_scope: truth,
    objective, returned_k: returned, truth_k: truthK, varied_factors: factors, claimed_single_factor: single,
  } = design
  let capacity: string | undefined
  if (disjoint === true && total != null && heldOut != null) {
    const remaining = total - heldOut
    capacity = remaining < 0 ? '无可用底库' : `${total} − ${heldOut} = ${remaining} 条`
  }
  const entries = [
    ['实验目标', objective],
    ['数据总量', total != null ? `${total} 条` : undefined],
    ['查询留出量', heldOut != null ? `${heldOut} 条` : undefined],
    ['查询与底库', disjoint == null ? undefined : disjoint ? '互斥' : '可重叠'],
    ['底库容量上限（按声明）', capacity],
    ['计划底库规模', sizes?.length ? `${sizes.join('、')} 条` : undefined],
    ['评测目标', goal && (evaluationGoalLabels[goal] ?? '其他')],
    ['候选库范围', candidate],
    ['真值范围', truth],
    ['返回数量', returned != null ? String(returned) : undefined],
    ['真值数量', truthK != null ? String(truthK) : undefined],
    ['变化因素', factors?.length ? factors.join('、') : undefined],
    ['单变量条件', single == null ? undefined : single ? '单变量' : '多变量'],
  ].filter(([, value]) => value)
  if (!entries.length) return null
  return (
    <section aria-label="结构化实验条件" className="mo-pr-declarations grid gap-2 rounded-xl bg-m3-surface-container-low p-3 m3-control-text text-m3-on-surface">
      <h3 className="font-medium">结构化实验条件</h3>
      <dl className="grid gap-y-2">
        {entries.map(([label, value]) => (
          <div key={label} className={`mo-pr-declaration ${label === '实验目标' || label === '候选库范围' || label === '真值范围' || label === '变化因素' ? 'is-text' : ''}`}>
            <dt className="text-m3-on-surface-variant">{label}</dt>
            <dd className="min-w-0 break-words">{value}</dd>
          </div>
        ))}
      </dl>
      {Object.entries(design.evidence_refs ?? {}).length > 0 ? <details>
        <summary>声明条件的来源标记</summary>
        <p>{[...new Set(Object.values(design.evidence_refs ?? {}).flat())].join('、')}</p>
      </details> : null}
    </section>
  )
}
