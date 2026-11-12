import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, BookOpen, CheckCircle2, ExternalLink, FileSignature, GraduationCap, ListChecks, Map as MapIcon, Radar, Sparkles, Undo2 } from 'lucide-react'

import { useQueryClient } from '@tanstack/react-query'

import { useProposalAction } from '@/api/proposals'
import { notebookErrorText, notebookKeys } from '@/api/notebooks'
import { routePaths } from '@/app/routePaths'
import { ExperimentReviewPanel } from '@/components/ExperimentReviewPanel'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import type { ExperimentDesign } from '@/types/experimentDesign'
import type { CheckpointResult, LandscapeLabel, ProposalQuestion, ProposalStage, ProposalView, ResearchContract } from '@/types/proposal'

import { KnowledgeMap } from './KnowledgeMap'

const STAGE_ORDER: ProposalStage[] = ['intake', 'landscape', 'converge', 'vet', 'contract']

/** Chat texts that kick off the first agent pass for a stage (button + one-shot auto). */
export const SCAN_LANDSCAPE_ASK = '先扫一遍全景'
export const BUILD_MAP_ASK = '帮我画一张这些背景概念的知识地图，每个节点出一道基础检查题。'
export const DRAFT_CONTRACT_ASK = '请根据已有全景起草研究契约：写清研究问题、范围、成功标准和假设。'
export const PROPOSE_DIRECTIONS_ASK = '请提出候选方向，并给每个方向做质询（新颖性、可行性、可证伪性等）。'
export const PROPOSE_TASKS_ASK = '请把研究契约拆成 1–4 个研究任务提议（没有代码就用仅论文）。'

type KickoffKind = 'landscape' | 'landscape-map' | 'converge' | 'vet' | 'contract-draft' | 'contract-tasks'

import { stageKickoffStarted } from './stageKickoffs'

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

export interface ProposalPanelProps {
  view: ProposalView
  viewing: ProposalStage
  busy: boolean
  onAsk: (text: string, opts?: { explain?: boolean }) => void
}

export function ProposalPanel({ view, viewing, busy, onAsk }: ProposalPanelProps) {
  const action = useProposalAction(view.conversation_id)
  const qc = useQueryClient()
  const [mapOpen, setMapOpen] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const run = async (a: Parameters<typeof action.mutateAsync>[0]) => {
    setError(null)
    try {
      const next = await action.mutateAsync(a)
      if (a.type === 'guidedOffer' && a.decision === 'accept') {
        void qc.invalidateQueries({ queryKey: notebookKeys.settings(view.conversation_id) })
      }
      return next
    } catch (e) {
      setError(notebookErrorText(e, '操作没有成功，请重试。'))
      return undefined
    }
  }
  const pending = busy || action.isPending
  const stageInfo = view.stages.find((s) => s.id === viewing)!
  const isCurrent = viewing === view.stage
  const design = view.experiment_design
  const review = view.experiment_review
  const experimentPending = Boolean(design || review) && review?.status !== 'conditionally_consistent'
  const experimentDraftNotice = design
    ? '以下文字可编辑，可能与上方结构化实验条件不同。请先核对待确认的实验条件。'
    : '以下文字可编辑。实验条件仍待核对。'
  const draftNotice = experimentPending ? experimentDraftNotice : undefined
  const earlier = STAGE_ORDER.indexOf(viewing) < STAGE_ORDER.indexOf(view.stage)
  const nodes = view.knowledge_map?.nodes ?? []
  const mapEdges = view.knowledge_map?.edges
  const kickoff = isCurrent && viewing === view.stage ? kickoffNeeded(view, view.stage) : null
  // One-shot auto agent turn when landing on a stage whose first pass is clearly automatic.
  const autoKickArmed = useRef<string | null>(null)
  useEffect(() => {
    if (!kickoff || pending || view.frontier?.open) return
    const key = `${view.conversation_id}:${kickoff}`
    if (stageKickoffStarted.has(key) || autoKickArmed.current === key) return
    stageKickoffStarted.add(key)
    autoKickArmed.current = key
    onAsk(KICKOFF_ASK[kickoff])
  }, [kickoff, pending, view.frontier?.open, view.conversation_id, onAsk])

  return (
    <aside className="mo-nb-col mo-pr-panel" aria-label="开题面板">
      <header className="mo-nb-col-head">
        <h2>{stageInfo.label}</h2>
        <div className="mo-nb-head-tools">
          {nodes.length ? (
            <button type="button" className="ui-btn ui-btn--secondary" onClick={() => setMapOpen(true)}>
              <MapIcon aria-hidden="true" />知识地图
            </button>
          ) : null}
        </div>
      </header>
      <div className="mo-nb-col-body mo-pr-body">
        {error ? <p role="alert" className="mo-pr-error">{error}</p> : null}
        <GuidedOfferCard view={view} busy={pending} onResolve={(decision) => void run({ type: 'guidedOffer', decision })} />
        {earlier ? (
          <div className="mo-pr-banner">
            <span>这是已完成的阶段。</span>
            <button type="button" className="ui-btn ui-btn--ghost" disabled={pending} onClick={() => void run({ type: 'back', stage: viewing })}>
              <Undo2 aria-hidden="true" />回到这一步修改
            </button>
          </div>
        ) : null}

        {isCurrent && view.frontier?.open ? <FrontierCards key={`${view.frontier.stage}-${view.frontier.round}`} questions={view.frontier.questions} busy={pending} onSubmit={(answers) => void run({ type: 'answers', answers })} /> : null}

        {viewing === 'intake' ? <IntakeView view={view} /> : null}
        {viewing === 'landscape' ? (
          <LandscapeWall view={view} busy={pending} isCurrent={isCurrent} onAsk={onAsk}
            onLabel={(itemId, label) => void run({ type: 'label', itemId, label })} />
        ) : null}
        {viewing === 'landscape' || viewing === 'converge' ? (
          <GapsView view={view} onOpenMap={() => setMapOpen(true)} onAsk={onAsk} />
        ) : null}
        {(['converge', 'vet', 'contract'] as ProposalStage[]).includes(viewing) && (
          <>
            <ExperimentReviewPanel review={review} busy={pending} onReview={isCurrent ? () =>
              onAsk('请核对当前实验设计。根据已有来源修订有冲突或待确认的条件，并写入研究契约。') : undefined} />
            {design && <ExperimentDeclarations design={design} />}
          </>
        )}
        {viewing === 'converge' ? (
          <>
            {!(view.contract.research_question || '').trim() ? (
              <StageKickoffCta
                testId="draft-contract"
                label="起草研究契约"
                hint="根据全景收敛出一个研究问题，并写入契约草案。"
                busy={pending} isCurrent={isCurrent}
                onAsk={() => onAsk(DRAFT_CONTRACT_ASK)}
                icon={<FileSignature aria-hidden="true" />}
              />
            ) : null}
            <ContractEditor contract={view.contract} busy={pending} compact draftNotice={draftNotice}
              onSave={(fields) => void run({ type: 'contract', fields })} />
          </>
        ) : null}
        {viewing === 'vet' ? (
          <DirectionsView view={view} busy={pending} isCurrent={isCurrent} onAsk={onAsk}
            onChoose={(directionId) => void run({ type: 'choose', directionId })}
            onResolve={(critiqueId, resolution) => void run({ type: 'resolve', critiqueId, resolution })} />
        ) : null}
        {viewing === 'contract' ? (
          <>
            {!(view.contract.research_question || '').trim() ? (
              <StageKickoffCta
                testId="draft-contract"
                label="起草研究契约"
                hint="契约还没有研究问题，先让 Agent 起草一版。"
                busy={pending} isCurrent={isCurrent}
                onAsk={() => onAsk(DRAFT_CONTRACT_ASK)}
                icon={<FileSignature aria-hidden="true" />}
              />
            ) : null}
            <ContractEditor contract={view.contract} busy={pending} draftNotice={draftNotice}
              onSave={(fields) => void run({ type: 'contract', fields })} />
            <TaskProposals view={view} busy={pending} isCurrent={isCurrent} onAsk={onAsk}
              onDerive={(ids) => void run({ type: 'derive', proposalIds: ids })} />
          </>
        ) : null}

        {view.answered.some((a) => a.stage === viewing) ? (
          <section className="mo-pr-section" aria-label="已回答">
            <h3>已回答</h3>
            <ul className="mo-pr-answered">
              {view.answered.filter((a) => a.stage === viewing).map((a) => (
                <li key={a.id}><span>{a.question}</span><strong>{a.answer}</strong>{a.source === 'default' ? <em>默认值</em> : null}</li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>
      {isCurrent && view.stage !== 'contract' ? (
        <footer className="mo-pr-foot">
          <p className={view.gate.ok ? 'is-ok' : ''}>{view.gate.ok ? '可以进入下一阶段' : view.gate.reason}</p>
          <button type="button" className={`ui-btn ${view.gate.ok ? 'ui-btn--primary' : 'ui-btn--secondary'}`} disabled={pending || view.gate.can_force === false}
            title={view.gate.can_force === false ? view.gate.reason ?? undefined : view.gate.ok ? undefined : '条件未满足；仍可手动跳过'}
            onClick={() => void run({ type: 'advance', force: !view.gate.ok })}>
            {view.gate.ok || view.gate.can_force === false ? '下一阶段' : '跳过，继续'}<ArrowRight aria-hidden="true" />
          </button>
        </footer>
      ) : null}
      <Dialog open={mapOpen} onOpenChange={setMapOpen}>
        <DialogContent className="mo-km-dialog">
          <DialogTitle className="mo-km-title">知识地图 · 基础检查</DialogTitle>
          <p className="mo-km-sub">点节点作答；答错会记为背景缺口。可以跳过，不影响继续开题。</p>
          <KnowledgeMap nodes={nodes} edges={mapEdges} busy={pending}
            onAnswer={async (nodeId, choice) => {
              const v = await run({ type: 'checkpoint', nodeId, choice })
              return v?.result as CheckpointResult | undefined
            }}
            onAskAgent={(text) => { setMapOpen(false); onAsk(text, { explain: true }) }} />
        </DialogContent>
      </Dialog>
    </aside>
  )
}

function FrontierCards({ questions, busy, onSubmit }: { questions: ProposalQuestion[]; busy: boolean; onSubmit: (a: { id: string; answer: string }[]) => void }) {
  const [answers, setAnswers] = useState<Record<string, string>>({})
  const [defaulted, setDefaulted] = useState<Record<string, boolean>>({})
  const [seenQuestions, setSeenQuestions] = useState(questions)
  if (seenQuestions !== questions) {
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
                <button key={o} type="button" role="radio" aria-checked={answers[q.id] === o && !defaulted[q.id]}
                  className={`ui-chip ${answers[q.id] === o && !defaulted[q.id] ? 'is-on' : ''}`} onClick={() => set(q.id, o)}>{o}</button>
              ))}
            </div>
          ) : null}
          <input className="mo-pr-input" aria-label={`回答：${q.question}`} placeholder="或者用自己的话回答" value={defaulted[q.id] ? '' : answers[q.id] ?? ''}
            onChange={(e) => set(q.id, e.target.value)} />
          <button type="button" className={`ui-chip mo-pr-default ${defaulted[q.id] ? 'is-on' : ''}`} onClick={() => set(q.id, '不知道', true)}>
            不知道，用推荐：{q.recommended_answer}
          </button>
        </article>
      ))}
      <button type="button" className="ui-btn ui-btn--primary" disabled={busy}
        onClick={() => onSubmit(questions.map((q) => ({ id: q.id, answer: answers[q.id] ?? '' })))}>
        提交回答
      </button>
      <p className="mo-pr-hint">没填的题会用推荐值，并记为“默认，未确认”的假设。</p>
    </section>
  )
}

function StageKickoffCta({ testId, label, hint, busy, isCurrent, onAsk, icon }: {
  testId: string; label: string; hint: string; busy: boolean; isCurrent: boolean
  onAsk: () => void; icon: ReactNode
}) {
  const can = isCurrent && !busy
  return (
    <div className="mo-pr-empty-cta" role="status">
      <p>{hint}</p>
      <button type="button" className="ui-btn ui-btn--primary" disabled={!can} data-testid={testId} onClick={onAsk}>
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

function LandscapeWall({ view, busy, isCurrent, onAsk, onLabel }: {
  view: ProposalView; busy: boolean; isCurrent: boolean
  onAsk: (text: string) => void; onLabel: (id: string, l: LandscapeLabel | null) => void
}) {
  if (!view.landscape.length) {
    return (
      <StageKickoffCta
        testId="scan-landscape"
        label="扫描全景"
        hint="Agent 会先扫描这个领域，再把代表工作按方法族摆在这里。"
        busy={busy} isCurrent={isCurrent}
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
                    <button key={l.value} type="button" disabled={busy} aria-pressed={i.label === l.value}
                      className={`ui-chip ${i.label === l.value ? 'is-on' : ''}`} onClick={() => onLabel(i.id, i.label === l.value ? null : l.value)}>{l.text}</button>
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

function GuidedOfferCard({ view, busy, onResolve }: {
  view: ProposalView
  busy: boolean
  onResolve: (decision: 'accept' | 'decline') => void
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
          <button type="button" className="ui-btn ui-btn--primary" disabled={busy} onClick={() => onResolve('accept')}>
            进入引导学习
          </button>
          <button type="button" className="ui-btn ui-btn--ghost" disabled={busy} onClick={() => onResolve('decline')}>
            先留在开题对话
          </button>
        </div>
      </div>
    </section>
  )
}

function GapsView({ view, onOpenMap, onAsk }: { view: ProposalView; onOpenMap: () => void; onAsk: (t: string) => void }) {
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
        <button type="button" className="ui-btn ui-btn--secondary" onClick={onOpenMap}><MapIcon aria-hidden="true" />打开知识地图做检查</button>
      ) : (
        <button type="button" className="ui-btn ui-btn--primary" data-testid="build-knowledge-map" onClick={() => onAsk(BUILD_MAP_ASK)}>生成知识地图</button>
      )}
    </section>
  )
}

function DirectionsView({ view, busy, isCurrent, onAsk, onChoose, onResolve }: {
  view: ProposalView; busy: boolean; isCurrent: boolean
  onAsk: (text: string) => void; onChoose: (id: string) => void
  onResolve: (id: string, r: 'accepted' | 'rebutted' | 'assumption') => void
}) {
  if (!view.directions.length) {
    return (
      <StageKickoffCta
        testId="propose-directions"
        label="提出候选方向"
        hint={`Agent 会提出 ${view.limits.directions.join('–')} 个候选方向并逐个质询（新颖性、可行性、可证伪性……）。`}
        busy={busy} isCurrent={isCurrent}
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
              <ul className="mo-pr-crits">
                {d.critiques.map((c) => (
                  <li key={c.id} className={`sev-${c.severity}`}>
                    <span className="mo-pr-crit-kind">{CRITIQUE_ZH[c.kind]} · {severityLabel(c.severity)}</span>
                    <p>{c.text}{c.evidence.length ? <small> 〔{c.evidence.join('、')}〕</small> : null}</p>
                    {c.resolution ? <em>{RESOLUTION_ZH[c.resolution]}</em> : (
                      <div className="mo-pr-chips">
                        {(['accepted', 'rebutted', 'assumption'] as const).map((r) => (
                          <button key={r} type="button" className="ui-chip" disabled={busy} onClick={() => onResolve(c.id, r)}>{RESOLUTION_ZH[r]}</button>
                        ))}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            ) : null}
            <button type="button" className={`ui-btn ${view.chosen_direction === d.id ? 'ui-btn--secondary' : 'ui-btn--primary'}`} disabled={busy || view.chosen_direction === d.id}
              onClick={() => onChoose(d.id)}>{view.chosen_direction === d.id ? '已选这个方向' : '选这个方向'}</button>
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
  } = design
  let capacity: string | undefined
  if (disjoint === true && total != null && heldOut != null) {
    const remaining = total - heldOut
    capacity = remaining < 0 ? '无可用底库' : `${total} − ${heldOut} = ${remaining} 条`
  }
  const entries = [
    ['数据总量', total != null ? `${total} 条` : undefined],
    ['查询留出量', heldOut != null ? `${heldOut} 条` : undefined],
    ['查询与底库', disjoint == null ? undefined : disjoint ? '互斥' : '可重叠'],
    ['底库容量上限（按声明）', capacity],
    ['计划底库规模', sizes?.length ? `${sizes.join('、')} 条` : undefined],
    ['评测目标', goal && evaluationGoalLabels[goal]],
    ['候选库范围', candidate],
    ['真值范围', truth],
  ].filter(([, value]) => value)
  if (!entries.length) return null
  return (
    <section aria-label="结构化实验条件" className="grid gap-2 rounded-xl bg-m3-surface-container-low p-3 text-sm text-m3-on-surface">
      <h3 className="font-medium">结构化实验条件</h3>
      <dl className="grid gap-y-2">
        {entries.map(([label, value]) => (
          <div key={label} className="grid grid-cols-[minmax(0,9rem)_1fr] gap-x-2">
            <dt className="text-m3-on-surface-variant">{label}</dt>
            <dd className="min-w-0 break-words">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

const LIST_FIELDS: { key: keyof ResearchContract; label: string }[] = [
  { key: 'scope', label: '范围' },
  { key: 'inclusion_criteria', label: '纳入标准' },
  { key: 'exclusion_criteria', label: '排除标准' },
  { key: 'success_criteria', label: '成功标准' },
  { key: 'must_cover', label: '必须覆盖' },
  { key: 'assumptions', label: '假设（含默认值）' },
  { key: 'unknowns', label: '未知 / 待验证' },
]

function contractDraft(contract: ResearchContract): Record<string, string> {
  return {
    research_question: contract.research_question ?? '',
    ...Object.fromEntries(LIST_FIELDS.map((f) => [f.key, ((contract[f.key] as string[]) ?? []).join('\n')])),
  }
}

function ContractEditor({ contract, busy, compact, draftNotice, onSave }: {
  contract: ResearchContract; busy: boolean; compact?: boolean; draftNotice?: string; onSave: (f: Partial<ResearchContract>) => void
}) {
  const [draft, setDraft] = useState<Record<string, string>>(() => contractDraft(contract))
  const [seenContract, setSeenContract] = useState(contract)
  if (seenContract !== contract) {
    setSeenContract(contract)
    setDraft(contractDraft(contract))
  }
  const fields = compact ? LIST_FIELDS.filter((f) => ['scope', 'success_criteria', 'assumptions'].includes(f.key)) : LIST_FIELDS
  const save = () => onSave({
    research_question: draft.research_question,
    ...Object.fromEntries(fields.map((f) => [f.key, (draft[f.key] ?? '').split('\n').map((x) => x.trim()).filter(Boolean)])),
  })
  const title = draftNotice ? '研究契约草稿' : '研究契约'
  return (
    <section className="mo-pr-section mo-pr-contract" aria-label={title}>
      <h3><FileSignature aria-hidden="true" />{title}{contract.version ? <small> v{contract.version}</small> : !draftNotice && <small> 草稿</small>}</h3>
      {draftNotice && <p className="text-sm text-m3-on-surface-variant">{draftNotice}</p>}
      <label className="mo-pr-field">
        <span>研究问题</span>
        <textarea rows={3} value={draft.research_question ?? ''} onChange={(e) => setDraft((d) => ({ ...d, research_question: e.target.value }))} />
      </label>
      {fields.map((f) => (
        <label key={f.key} className="mo-pr-field">
          <span>{f.label}<small>每行一条</small></span>
          <textarea rows={Math.max(2, (draft[f.key] ?? '').split('\n').length)} value={draft[f.key] ?? ''} onChange={(e) => setDraft((d) => ({ ...d, [f.key]: e.target.value }))} />
        </label>
      ))}
      <button type="button" className="ui-btn ui-btn--secondary" disabled={busy} onClick={save}>保存契约</button>
    </section>
  )
}

function TaskProposals({ view, busy, isCurrent, onAsk, onDerive }: {
  view: ProposalView; busy: boolean; isCurrent: boolean
  onAsk: (text: string) => void; onDerive: (ids: string[]) => void
}) {
  const [picked, setPicked] = useState<string[]>([])
  if (!view.task_proposals.length) {
    const hasRq = Boolean((view.contract.research_question || '').trim())
    if (!hasRq) return null
    return (
      <StageKickoffCta
        testId="propose-tasks"
        label="拆成研究任务"
        hint="契约定稿后，Agent 会把它拆成 1–4 个研究任务（可选“仅论文”）。"
        busy={busy} isCurrent={isCurrent}
        onAsk={() => onAsk(PROPOSE_TASKS_ASK)}
        icon={<ListChecks aria-hidden="true" />}
      />
    )
  }
  const open = view.task_proposals.filter((t) => !t.task_id)
  return (
    <section className="mo-pr-section" aria-label="派生任务">
      <h3>派生研究任务</h3>
      <ul className="mo-pr-tasks">
        {view.task_proposals.map((t) => (
          <li key={t.id}>
            {t.task_id ? (
              <Link to={routePaths.tasks.section(t.task_id, 'plan')} className="mo-pr-task-link"><CheckCircle2 aria-hidden="true" />{t.title}<span>已创建 · 去看计划</span></Link>
            ) : (
              <label>
                <input type="checkbox" checked={picked.includes(t.id)} onChange={(e) => setPicked((p) => (e.target.checked ? [...p, t.id] : p.filter((x) => x !== t.id)))} />
                <span><strong>{t.title}</strong><small>{t.research_mode === 'paper_only' ? '仅论文' : '仓库 + 论文'} · {t.goal}</small></span>
              </label>
            )}
          </li>
        ))}
      </ul>
      {open.length ? (
        <button type="button" className="ui-btn ui-btn--primary" disabled={busy || !picked.length || view.gate.can_derive === false} onClick={() => { onDerive(picked); setPicked([]) }}>
          {picked.length ? `冻结契约并创建 ${picked.length} 个任务` : '先勾选要创建的任务'}
        </button>
      ) : null}
    </section>
  )
}
