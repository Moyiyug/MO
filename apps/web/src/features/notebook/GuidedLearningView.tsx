import { useQueryClient } from '@tanstack/react-query'
import {
  ArrowRight,
  Check,
  CircleHelp,
  FileCode2,
  Flag,
  Layers,
  Lightbulb,
  LoaderCircle,
  LogOut,
  MessageCircleQuestion,
  MoreVertical,
  Settings2,
  RotateCcw,
  SkipForward,
  Sparkles,
  Target,
  X,
} from 'lucide-react'
import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from 'react'

import { notebookKeys, useGuided, useGuidedAction, useGuidedStart, useNotebookRunBlocked } from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { BrandLoader, PhaseText, Skeleton } from '@/components/ui/loading'
import { usePhaseCycle } from '@/components/ui/usePhaseCycle'
import { Menu, type MenuItem } from '@/components/ui/menu'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'
import type { GuidedActionName, GuidedCode, GuidedLevel, GuidedSession, GuidedState, GuidedStep } from '@/types/notebook'

import { InlineCode } from './InlineCode'
import { guidedActionOutcome, guidedErrorText, recordedAnswerErrorCopy, repeatsGuidedAction, type GuidedAttempt } from './guidedActionResult'
import { lensOption } from './lens'
import { notebookWriteUnconfirmed } from './notebookWrites'
import { GUIDED_LENS_NOTE } from './settingsWrite'
import { NotebookMarkdown } from './NotebookMarkdown'
import { codeOnFirstMention } from './notebookText'
import type { ChunkIndex } from './useChunkIndex'

export interface GuidedLearningViewProps {
  /** Retain drafts and mutation ownership, but stop reads and hide controls in chat mode. */
  active?: boolean
  notebookId: string
  chunks: ChunkIndex
  enabledSources: number
  onOpenRef: (ref: string) => void
  onExit: () => void
  onReviewCards: () => void
  onWeakQuiz: () => void
  /** The shared 对话/引导学习 segmented control (AUDIT A1/E1). */
  modeSwitch?: ReactNode
  lensSwitch?: ReactNode
  onOpenSettings?: () => void
  /** Prefill StartScreen goal (e.g. accepted 开题 guided offer topic). */
  initialGoal?: string
}

const LEVELS: { level: GuidedLevel; label: string; hint: string }[] = [
  { level: 'intro', label: '入门', hint: '先建立直觉：每块代码负责什么' },
  { level: 'mainline', label: '读懂主流程', hint: '顺着调用链说清数据怎么流动' },
  { level: 'modify', label: '能改代码', hint: '吃透关键实现与取舍，能自己动手' },
]

const BUSY_LABEL: Record<string, string> = {
  plan: '正在根据仓库规划学习路线…',
  teach: '正在准备这一步的讲解…',
  grade: '正在批改…',
  aside: '正在回答你的问题…',
  hint: '正在想提示…',
  reveal: '正在整理答案和讲解…',
}

const HINT_LABEL = ['', '点拨', '看代码', '答案']

const stripRefs = (text: string) => text.replace(/\s*\[S\d+(?:\.\d+)?\]/g, '').trim()
type Act = (name: GuidedActionName, text?: string) => Promise<'accepted' | 'rejected' | 'unknown'>

/** 引导学习: a dedicated tutoring view (route rail + lesson + check card), driven by the server phase machine. */
export function GuidedLearningView(props: GuidedLearningViewProps) {
  const { notebookId, active = true } = props
  const guided = useGuided(notebookId, active)
  const action = useGuidedAction()
  const runBlocked = useNotebookRunBlocked(notebookId)
  const client = useQueryClient()
  const session = guided.data?.session ?? null
  const wasBusy = useRef<string | null>(null)
  useEffect(() => {
    if (!active) return
    // When a background job finishes, mastery (flashcards) may have changed.
    if (wasBusy.current && !session?.busy) void client.invalidateQueries({ queryKey: notebookKeys.mastery(notebookId) })
    wasBusy.current = session?.busy ?? null
  }, [session?.busy, client, notebookId, active])

  const [uncertain, setUncertain] = useState<GuidedAttempt | null>(null)
  const [lastAttempt, setLastAttempt] = useState<GuidedAttempt | null>(null)
  const [readStatus, setReadStatus] = useState<'idle' | 'read' | 'error' | 'continued'>('idle')
  const [checkingBeforeWrite, setCheckingBeforeWrite] = useState(false)
  const unresolved = Boolean(uncertain && guidedActionOutcome(uncertain, session) === 'unknown')
  const unknown = unresolved && readStatus !== 'continued'
  const pending = action.isPending || unknown || checkingBeforeWrite
  async function verifyAction() {
    const result = await guided.refetch()
    setReadStatus(result.isError ? 'error' : 'read')
  }
  const act: Act = async (name, text) => {
    if (!active || pending || !session || session.busy || (name === 'restart' && runBlocked)) return 'rejected'
    let before = session
    if (uncertain && readStatus === 'continued') {
      setCheckingBeforeWrite(true)
      const result = await guided.refetch()
      setCheckingBeforeWrite(false)
      const current = result.data?.session
      if (result.isError || !result.data) return 'rejected'
      const outcome = guidedActionOutcome(uncertain, result.data.session)
      if (outcome !== 'unknown') {
        setUncertain(null)
        setReadStatus('idle')
        if (outcome === 'recorded' && repeatsGuidedAction(uncertain, { before: session, name, text })) return 'accepted'
        if (outcome === 'failed') return 'rejected'
      }
      if (!current || current.busy || current.id !== session.id ||
        current.phase !== session.phase || current.current_step !== session.current_step) return 'rejected'
      before = current
    }
    setUncertain(null)
    setReadStatus('idle')
    const attempt = { before, name, text }
    setLastAttempt(attempt)
    try {
      const result = await action.mutateAsync({ notebookId, action: name, text })
      return guidedActionOutcome(attempt, result.session) === 'failed' ? 'rejected' : 'accepted'
    } catch (error) {
      if (!notebookWriteUnconfirmed(error)) return 'rejected'
      setUncertain(attempt)
      return 'unknown'
    }
  }

  let body: ReactNode
  if (guided.isLoading) body = <div className="mo-guided-center"><Skeleton shape="lesson" className="w-full max-w-xl" /></div>
  else if (!session) body = guided.data ? <StartScreen {...props} state={guided.data} runBlocked={runBlocked || pending} reload={guided.refetch} /> : null
  else if (session.phase === 'planning' || (session.phase === 'failed' && !session.steps.length)) body = active ? <Planning session={session} onRetry={() => void act('retry')} pending={pending} /> : null
  else if (session.phase === 'ready') body = <RoutePreview session={session} onBegin={() => void act('begin')} pending={pending} />
  else if (session.phase === 'done') body = <Completion session={session} {...props} onRestart={() => void act('restart')} restartBlocked={pending || runBlocked || Boolean(session.busy)} />
  else body = <Learning key={session.id} session={session} {...props} act={act} pending={pending}
    recordedAnswer={lastAttempt?.name === 'answer' && guidedActionOutcome(lastAttempt, session) === 'recorded'} />

  return (
    <section className="mo-nb-chat mo-guided" aria-label="引导学习" hidden={!active} inert={!active} style={!active ? { display: 'none' } : undefined}>
      {active ? <header className="mo-nb-col-head mo-guided-head">
        <h2 className="sr-only">引导学习</h2>
        {props.modeSwitch ?? <h2 aria-hidden="true">引导学习</h2>}
        {props.lensSwitch}
        <Menu
          label="引导学习操作"
          className="ml-auto"
          items={[
            ...(session && session.phase !== 'planning'
              ? [{ key: 'restart', label: '重新开始', icon: <RotateCcw aria-hidden="true" />, disabled: Boolean(session.busy) || runBlocked || pending, confirm: { text: '放弃当前路线，重新设定目标？', confirmLabel: '重新开始' }, onSelect: () => void act('restart') } satisfies MenuItem]
              : []),
            ...(props.onOpenSettings ? [{ key: 'settings', label: '学习目标与对话设置', icon: <Settings2 aria-hidden="true" />, onSelect: props.onOpenSettings } satisfies MenuItem] : []),
            { key: 'exit', label: '回到对话（进度保留）', icon: <LogOut aria-hidden="true" />, onSelect: props.onExit },
          ]}
          trigger={(triggerProps) => (
            <button type="button" className="ui-btn ui-btn--ghost ui-btn--icon" aria-label="引导学习操作" {...triggerProps}>
              <MoreVertical aria-hidden="true" />
            </button>
          )}
        />
      </header> : null}
      {guided.isError ? (
        <ActionFeedback state={session ? 'stale' : 'read-error'} description="无法读取学习路线。"
          action={<button type="button" className="ui-btn ui-btn--secondary" onClick={() => void guided.refetch()}>重新读取</button>} />
      ) : null}
      {unknown ? (
        <ActionFeedback state="unknown" description={readStatus === 'error' ? '路线读取失败，输入已保留。'
          : readStatus === 'read' ? '已读取当前路线，仍无法确认这次操作。' : '暂时无法确认这次学习操作的结果。输入会保留。'}
          action={<div className="flex flex-wrap gap-2">
            <button type="button" className="ui-btn ui-btn--secondary" disabled={guided.isFetching} onClick={() => void verifyAction()}>核对路线状态</button>
            {readStatus === 'read' && !session?.busy ? (
              <button type="button" className="ui-btn ui-btn--secondary" disabled={guided.isFetching} onClick={() => setReadStatus('continued')}>保留输入并继续</button>
            ) : null}
          </div>} />
      ) : null}
      {readStatus === 'continued' && unresolved ? <ActionFeedback state="unknown" description="前一次操作仍无法确认。可以继续按当前路线操作。" /> : null}
      {action.isError && !notebookWriteUnconfirmed(action.error) ? (
        <ActionFeedback state="submit-error" description={guidedErrorText(action.error, '操作失败，请重试。')} />
      ) : null}
      {action.isPending && !session?.busy ? <ActionFeedback state="pending" /> : null}
      <div className="mo-guided-body">{body}</div>
    </section>
  )
}

function StartScreen({ notebookId, enabledSources, state, runBlocked = false, initialGoal, reload }: GuidedLearningViewProps & {
  state: GuidedState
  runBlocked?: boolean
  reload: ReturnType<typeof useGuided>['refetch']
}) {
  const start = useGuidedStart()
  const composing = useRef(false)
  const levelName = useId()
  const [goal, setGoal] = useState(() => (initialGoal || '').trim())
  const [level, setLevel] = useState<GuidedLevel>('mainline')
  const weak = state.weak_concepts
  const [readStatus, setReadStatus] = useState<'idle' | 'read' | 'error' | 'continued'>('idle')
  const [reading, setReading] = useState(false)
  const unknown = start.isError && notebookWriteUnconfirmed(start.error) && readStatus !== 'continued'
  const blocked = runBlocked || !enabledSources || start.isPending || reading || unknown
  const verify = async () => {
    setReading(true)
    const result = await reload()
    setReading(false)
    setReadStatus(result.isError ? 'error' : 'read')
    return !result.isError && result.data?.session === null
  }
  const submit = async () => {
    if (blocked || composing.current) return
    if (readStatus === 'continued' && !await verify()) return
    setReadStatus('idle')
    start.mutate({ notebookId, goal: goal.trim() || state.suggested_goal, level })
  }
  return (
    <form className="mo-guided-start" onSubmit={(event) => event.preventDefault()}>
      <p className="mo-guided-kicker"><Sparkles className="size-3.5" aria-hidden="true" />一步一步带你读懂这个仓库</p>
      <h3>这次想学到什么程度？</h3>
      <p className="mo-guided-lead">MO 会按调用顺序排一条 4-6 步的路线。每步讲一小块（都带出处），再用一道题确认你真懂了；卡住时给三级提示。</p>
      <label className="mo-guided-field">
        <span>学习目标</span>
        <input value={goal} maxLength={400} placeholder={state.suggested_goal || '例如：读懂 HNSW 的插入与查询流程'}
          onChange={(event) => setGoal(event.target.value)}
          onCompositionStart={() => { composing.current = true }}
          onCompositionEnd={() => { composing.current = false }}
          onKeyDown={(event) => {
            if (!shouldSubmitOnEnter(event, composing.current)) return
            event.preventDefault()
            void submit()
          }} />
      </label>
      <fieldset className="mo-guided-levels" aria-label="目标程度">
        {LEVELS.map((item, index) => (
          <label key={item.level}>
            <input className="sr-only" type="radio" name={levelName} checked={level === item.level} onChange={() => setLevel(item.level)} />
            <span className="mo-guided-level-mark" aria-hidden="true">{[0, 1, 2].map((bar) => <i key={bar} className={bar <= index ? 'is-on' : ''} />)}</span>
            <b>{item.label}</b>
            <small>{item.hint}</small>
          </label>
        ))}
      </fieldset>
      {weak.length ? (
        <p className="mo-guided-weak">
          <span>优先安排你的薄弱概念：</span>
          {weak.slice(0, 3).map((item) => <span key={item.concept_key} className="ui-tag">{item.term.replaceAll('`', '')}</span>)}
          {weak.length > 3 ? <span className="ui-tag" data-tip={weak.slice(3).map((item) => item.term.replaceAll('`', '')).join('、')}>+{weak.length - 3}</span> : null}
        </p>
      ) : null}
      {unknown ? <ActionFeedback state="unknown" description={readStatus === 'error' ? '路线读取失败，目标已保留。'
        : readStatus === 'read' ? '当前没有学习路线，仍无法确认前一次提交。' : '暂时无法确认是否已开始规划。'}
        action={<div className="flex flex-wrap gap-2">
          <button type="button" className="ui-btn ui-btn--secondary" disabled={reading} onClick={() => void verify()}>核对路线状态</button>
          {readStatus === 'read' ? <button type="button" className="ui-btn ui-btn--secondary" disabled={reading} onClick={() => setReadStatus('continued')}>保留输入并继续</button> : null}
        </div>} />
        : readStatus === 'continued' ? <ActionFeedback state="unknown" description="前一次提交仍无法确认。可以编辑目标并重新规划。" />
        : start.isError ? <ActionFeedback state="submit-error" description={guidedErrorText(start.error, '无法开始，请重试。')} />
          : start.isPending ? <ActionFeedback state="pending" title={BUSY_LABEL.plan} /> : null}
      <button type="button" className="ui-btn ui-btn--primary mo-guided-cta" disabled={blocked} onClick={() => void submit()}>
        {start.isPending ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Flag aria-hidden="true" />}
        规划学习路线
      </button>
      {enabledSources === 0 ? <p className="mo-nb-muted text-xs">先在左栏添加并勾选来源（推荐一个代码仓库）。</p> : null}
    </form>
  )
}

function Planning({ session, onRetry, pending }: { session: GuidedSession; onRetry: () => void; pending: boolean }) {
  if (session.phase === 'failed') {
    return (
      <div className="mo-guided-center">
        <GuidedGoal goal={session.goal} />
        <ActionFeedback state="submit-error" description={session.error ?? '学习路线生成失败。'} />
        <button type="button" className="ui-btn ui-btn--primary" disabled={pending || Boolean(session.busy)} onClick={onRetry}><RotateCcw aria-hidden="true" />重试</button>
      </div>
    )
  }
  return <div className="mo-guided-preview"><GuidedGoal goal={session.goal} /><PlanningLoader /></div>
}

const PLAN_PHASES = ['读取调用路径…', '梳理概念依赖…', '排出学习路线…']

/** Planning (AUDIT §4.1): brand loader + phase text, and six skeleton route nodes lighting up one by one. */
function PlanningLoader() {
  const phase = usePhaseCycle(PLAN_PHASES, true, 6000)
  return (
    <div className="mo-guided-center" role="status" aria-label={BUSY_LABEL.plan}>
      <BrandLoader size={64} label={BUSY_LABEL.plan} />
      <PhaseText text={phase} />
      <ol className="mo-guided-ghost-route" aria-hidden="true">
        {[0, 1, 2, 3, 4, 5].map((index) => <li key={index} style={{ animationDelay: `${index * 0.5}s` }}><i /><span /></li>)}
      </ol>
      <p className="mo-guided-sub">通常 20–60 秒，会结合你的薄弱概念。</p>
    </div>
  )
}

function RoutePreview({ session, onBegin, pending }: { session: GuidedSession; onBegin: () => void; pending: boolean }) {
  return (
    <div className="mo-guided-preview">
      <p className="mo-guided-kicker"><Layers className="size-3.5" aria-hidden="true" />学习路线 · {session.steps.length} 步</p>
      <GuidedGoal goal={session.goal} />
      <ol className="mo-guided-route">
        {session.steps.map((step) => (
          <li key={step.index}>
            <span className="mo-guided-dot">{step.index + 1}</span>
            <div>
              <b>{step.title}</b>
              <small><InlineCode text={step.objective} /></small>
            </div>
          </li>
        ))}
      </ol>
      <button type="button" className="ui-btn ui-btn--primary mo-guided-cta" disabled={pending || Boolean(session.busy)} onClick={onBegin}>
        {session.busy ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <ArrowRight aria-hidden="true" />}
        开始第 1 步
      </button>
    </div>
  )
}

function GuidedGoal({ goal }: { goal: string }) {
  const [open, setOpen] = useState(false)
  const chars = Array.from(goal.replace(/\s+/g, ' ').trim())
  if (chars.length <= 42) return <h3>{goal}</h3>
  return (
    <>
      <h3>{chars.slice(0, 42).join('')}…</h3>
      <details className="m3-guided-goal" onToggle={(event) => setOpen(event.currentTarget.open)}>
        <summary>{open ? '收起完整目标' : '查看完整目标'}</summary>
        {open ? <p>{goal}</p> : null}
      </details>
    </>
  )
}

function Rail({ session }: { session: GuidedSession }) {
  const done = session.steps.filter((step) => step.status === 'mastered' || step.status === 'weak' || step.status === 'skipped').length
  const [open, setOpen] = useState(false)
  return (
    <details className="m3-guided-route" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>完整学习路线 · 第 {session.current_step + 1}/{session.steps.length} 步</summary>
      {open ? <nav className="mo-guided-rail" aria-label="学习路线">
      <p className="mo-guided-rail-head"><span>已结束的步骤</span><b>{done}/{session.steps.length}</b></p>
      <ol>
        {session.steps.map((step) => (
          <RailStep key={step.index} step={step} current={step.index === session.current_step} />
        ))}
      </ol>
      </nav> : null}
    </details>
  )
}

function RailStep({ step, current }: { step: GuidedStep; current: boolean }) {
  const icon = step.status === 'mastered' ? <Check className="size-3" aria-hidden="true" /> : step.status === 'weak' ? '!' : step.status === 'skipped' ? <SkipForward className="size-3" aria-hidden="true" /> : step.index + 1
  const label = { mastered: '已掌握', weak: '需复习', skipped: '已跳过', current: '进行中', pending: '未开始' }[step.status]
  return (
    <li className={`is-${current ? 'current' : step.status}`} aria-current={current ? 'step' : undefined}>
      <span className="mo-guided-dot" aria-hidden="true">{icon}</span>
      <div>
        <b>{step.title}</b>
        <small>{label}</small>
      </div>
    </li>
  )
}

function CodeBlock({ code, note, onOpenRef }: { code: GuidedCode; note?: string; onOpenRef: (ref: string) => void }) {
  const lines = code.text.split('\n')
  const [wrap, setWrap] = useState(false)
  const long = lines.some((line) => line.length > 72)
  return (
    <figure className={`mo-guided-code ${wrap ? 'is-wrap' : ''}`}>
      <figcaption>
        <FileCode2 className="size-3.5" aria-hidden="true" />
        <span>{code.path}:{code.start_line}-{code.end_line}</span>
        {long ? (
          <button type="button" className="mo-guided-wrap" aria-pressed={wrap} onClick={() => setWrap((value) => !value)}>
            {wrap ? '不换行' : '自动换行'}
          </button>
        ) : null}
        <button type="button" onClick={() => onOpenRef(code.ref)} title="在左栏打开源码并定位">打开 {code.ref}</button>
      </figcaption>
      <pre>
        {lines.map((line, index) => (
          <span key={index} className="mo-guided-line"><i>{code.start_line + index}</i>{line || ' '}{'\n'}</span>
        ))}
      </pre>
      {note ? <p className="mo-guided-code-note"><InlineCode text={note} /></p> : null}
    </figure>
  )
}

function Learning({ session, chunks, onOpenRef, act, pending, recordedAnswer }: GuidedLearningViewProps & {
  session: GuidedSession
  act: Act
  pending: boolean
  recordedAnswer: boolean
}) {
  const step = session.steps[session.current_step]
  const lesson = session.lesson
  const md = (content: string, className = '') => <NotebookMarkdown content={content} chunks={chunks} onSourceRef={onOpenRef} className={`mo-msg-prose ${className}`} />
  const texts = useMemo(() => {
    if (!lesson) return null
    const [conclusion, ...rest] = codeOnFirstMention([lesson.conclusion, ...lesson.points, lesson.details ?? ''])
    return { conclusion, points: rest.slice(0, lesson.points.length), details: rest[lesson.points.length] }
  }, [lesson])
  return (
    <div className="mo-guided-main">
        <div className="m3-guided-position">
          <p className="mo-guided-kicker"><Target className="size-4" aria-hidden="true" />当前学习目标</p>
          <GuidedGoal goal={session.goal} />
          <p className="mo-guided-lens" role="note">
            {session.preference_snapshot ? `本路线使用：${lensOption(session.preference_snapshot.lens).label}。 ` : ''}{GUIDED_LENS_NOTE}
          </p>
        </div>
        {step ? (
          <h4 className="m3-guided-step">第 {session.current_step + 1}/{session.steps.length} 步 · {step.title}</h4>
        ) : null}
        <Rail session={session} />
        {session.phase === 'failed' ? (
          <div className="mo-guided-card">
            <ActionFeedback state="submit-error" description={session.error ?? '这一步生成失败。'} />
            <button type="button" className="ui-btn ui-btn--primary" disabled={pending || Boolean(session.busy)} onClick={() => void act('retry')}><RotateCcw aria-hidden="true" />重试这一步</button>
          </div>
        ) : session.error && !session.busy ? <ActionFeedback state="submit-error"
          description={recordedAnswer ? recordedAnswerErrorCopy(session.error) : session.error} /> : null}
        {!lesson && session.busy === 'teach' ? <LessonSkeleton /> : null}
        {lesson && texts ? (
          <article key={session.current_step} className="mo-guided-lesson" aria-label="讲解">
            <div className="m3-guided-conclusion">{md(texts.conclusion, 'mo-guided-conclusion')}</div>
            {texts.points.length ? (
              <ol className="mo-guided-points">
                {texts.points.map((point, index) => <li key={index}>{md(point)}</li>)}
              </ol>
            ) : null}
            {lesson.code ? <CodeBlock code={lesson.code} note={lesson.code_note} onOpenRef={onOpenRef} /> : null}
            {texts.details ? (
              <details className="mo-guided-details mo-more">
                <summary>展开详情</summary>
                {md(texts.details)}
              </details>
            ) : null}
          </article>
        ) : null}
        {lesson && !session.check && session.busy === 'teach' ? (
          <div className="mo-guided-check is-loading" role="status" aria-label="正在出一道检查题">
            <PhaseText className="mo-thinking" text="正在出一道检查题…" leading={<BrandLoader size={24} label="MO 正在思考" className="mo-thinking-mark" />} />
            <Skeleton shape="row" />
          </div>
        ) : null}
        {session.check && ['checking', 'answered', 'revealed'].includes(session.phase) ? (
          <CheckCard key={`${session.current_step}:${JSON.stringify(session.check)}`} session={session} md={md} onOpenRef={onOpenRef} act={act} pending={pending} />
        ) : null}
    </div>
  )
}

function LessonSkeleton() {
  return (
    <div className="mo-guided-lesson is-loading" role="status" aria-label={BUSY_LABEL.teach}>
      <PhaseText className="mo-thinking" text={BUSY_LABEL.teach} leading={<BrandLoader size={24} label="MO 正在思考" className="mo-thinking-mark" />} />
      <Skeleton shape="lesson" />
    </div>
  )
}

function CheckCard({
  session,
  md,
  onOpenRef,
  act,
  pending,
}: {
  session: GuidedSession
  md: (content: string, className?: string) => ReactNode
  onOpenRef: (ref: string) => void
  act: Act
  pending: boolean
}) {
  const check = session.check!
  const [draft, setDraft] = useState('')
  const [submitted, setSubmitted] = useState<{ draft: string; attempt: GuidedAttempt } | null>(null)
  const composing = useRef(false)
  const busy = Boolean(session.busy) || pending
  const open = session.phase === 'checking'
  const last = session.steps.length - 1 === session.current_step
  if (submitted && !session.busy) {
    const outcome = guidedActionOutcome(submitted.attempt, session)
    if (outcome === 'recorded') {
      if (draft === submitted.draft) setDraft('')
      setSubmitted(null)
    } else if (outcome === 'failed') setSubmitted(null)
  }
  const submit = async () => {
    const text = draft.trim()
    if (!text || busy || composing.current) return
    setSubmitted({ draft, attempt: { before: session, name: 'answer', text } })
    if (await act('answer', text) === 'rejected') setSubmitted(null)
  }
  // Feedback, hints and asides in the order they happened.
  const feed: { key: string; t: number; node: ReactNode }[] = []
  session.feedback.forEach((item, index) => {
    feed.push({
      key: `f${index}`,
      t: item.t ?? index * 3,
      node: (
        <div className={`mo-guided-feedback is-${item.verdict} ${index === session.feedback.length - 1 ? 'is-latest' : ''}`}>
          <p className="mo-guided-you"><span>你的回答</span><InlineCode text={stripRefs(item.answer)} /></p>
          <p className="mo-guided-verdict">
            {item.verdict === 'correct' ? <Check className="size-3.5" aria-hidden="true" /> : <X className="size-3.5" aria-hidden="true" />}
            <b>{item.verdict === 'correct' ? '答对了' : item.verdict === 'partial' ? '部分正确' : '还不对'}</b>
            <span><InlineCode text={stripRefs(item.text)} /></span>
          </p>
          {item.missing.length && item.verdict !== 'correct' ? <p className="mo-guided-missing">还差：{item.missing.join('；')}</p> : null}
        </div>
      ),
    })
  })
  session.hints.filter((h) => h.level < 3).forEach((hint) => {
    feed.push({
      key: `h${hint.level}`,
      t: hint.t ?? hint.level * 3 + 1,
      node: (
        <div className="mo-guided-hint">
          <p className="mo-guided-hint-head"><Lightbulb className="size-3.5" aria-hidden="true" />提示 {hint.level}/3 · {HINT_LABEL[hint.level]}</p>
          {md(hint.text)}
          {hint.code ? <CodeBlock code={hint.code} onOpenRef={onOpenRef} /> : null}
        </div>
      ),
    })
  })
  session.asides.forEach((aside, index) => {
    feed.push({
      key: `a${index}`,
      t: aside.t ?? 100 + index,
      node: (
        <div className="mo-guided-aside">
          <p className="mo-guided-hint-head"><MessageCircleQuestion className="size-3.5" aria-hidden="true" />题外话 · {aside.question}</p>
          {md(aside.answer)}
          {open ? <p className="mo-guided-back">回到上面的问题继续 ↑</p> : null}
        </div>
      ),
    })
  })
  const latestFeedback = session.feedback.at(-1)
  return (
    <section className={`mo-guided-check ${open ? 'is-open' : ''} ${session.phase === 'answered' ? 'is-correct' : ''}`} aria-label="检查题">
      <p className="mo-guided-check-label"><CircleHelp className="size-3.5" aria-hidden="true" />检查一下{session.attempts ? ` · 已答 ${session.attempts} 次` : ''}</p>
      <p className="mo-guided-question"><InlineCode text={check.question} /></p>
      <p className="sr-only" role="status">{latestFeedback ? `答题反馈：${stripRefs(latestFeedback.text)}` : ''}</p>
      <div className="mo-guided-feed">
        {feed.sort((a, b) => a.t - b.t).map((item) => <div key={item.key}>{item.node}</div>)}
      </div>
      {session.remediation ? (
        <div className="mo-guided-remedy">
          <p className="mo-guided-hint-head"><Lightbulb className="size-3.5" aria-hidden="true" />{session.remediation.reason === 'direct' ? '直接看答案' : session.remediation.reason === 'hint' ? '提示 3/3 · 答案' : '三次没答上，来看答案'}</p>
          <p className="mo-guided-answer"><span>参考答案</span></p>
          {md(session.remediation.answer)}
          {session.remediation.takeaway ? <p className="mo-guided-takeaway"><b>记住：</b><InlineCode text={stripRefs(session.remediation.takeaway)} /></p> : null}
          {session.remediation.fix ? <p className="mo-guided-fix"><b>纠正：</b><InlineCode text={stripRefs(session.remediation.fix)} /></p> : null}
          {session.remediation.explanation ? (
            <details className="mo-guided-details">
              <summary>为什么是这样</summary>
              {md(session.remediation.explanation)}
            </details>
          ) : null}
          <p className="mo-nb-muted text-xs">这个概念已加入记忆卡片「再看看」。</p>
        </div>
      ) : null}
      {session.phase === 'answered' ? <p className="mo-guided-done-line"><Check className="size-4" aria-hidden="true" />这一步掌握了。</p> : null}
      {busy && session.busy && session.busy !== 'teach' ? (
        <div className="mo-guided-grading" role="status">
          <PhaseText className="mo-thinking" text={session.busy === 'grade' ? '对照参考答案…' : BUSY_LABEL[session.busy]} leading={<BrandLoader size={24} label="MO 正在思考" className="mo-thinking-mark" />} />
        </div>
      ) : null}

      <form className="mo-guided-input" onSubmit={(event) => event.preventDefault()}>
        <textarea
          aria-label={open ? '你的回答' : '还有疑问'}
          rows={open ? 3 : 2}
          value={draft}
          readOnly={Boolean(session.busy) || pending}
          placeholder={open ? '用一两句话回答；也可以问别的问题，或输入「直接告诉我」' : '还有疑问？随便问，答完再继续'}
          onChange={(event) => setDraft(event.target.value)}
          onCompositionStart={() => { composing.current = true }}
          onCompositionEnd={() => { composing.current = false }}
          onKeyDown={(event) => {
            if (shouldSubmitOnEnter(event, composing.current)) {
              event.preventDefault()
              void submit()
            }
          }}
        />
        <div className="mo-guided-actions">
          {open ? (
            <>
              <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" disabled={busy} onClick={() => act('hint')} data-tip="三级提示：点拨 → 指向代码行 → 答案">
                <Lightbulb aria-hidden="true" />提示 {Math.min(session.hint_level + 1, 3)}/3
              </button>
              <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" disabled={busy} onClick={() => act('skip')}>
                <SkipForward aria-hidden="true" />我懂了，跳过
              </button>
              <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" disabled={busy} onClick={() => act('reveal')}>直接告诉我</button>
              <button type="button" className="ui-btn ui-btn--primary ui-btn--sm ml-auto" disabled={busy || !draft.trim()} onClick={() => void submit()}>提交</button>
            </>
          ) : (
            <>
              <button type="button" className="ui-btn ui-btn--ghost ui-btn--sm" disabled={busy || !draft.trim()} onClick={() => void submit()}><MessageCircleQuestion aria-hidden="true" />提问</button>
              <button type="button" className="ui-btn ui-btn--primary ui-btn--sm ml-auto" disabled={busy} onClick={() => act('next')}>
                {last ? '完成学习' : '下一步'}<ArrowRight aria-hidden="true" />
              </button>
            </>
          )}
        </div>
      </form>
    </section>
  )
}

function Completion({ session, onOpenRef, onReviewCards, onWeakQuiz, onRestart, restartBlocked }: GuidedLearningViewProps & { session: GuidedSession; onRestart: () => void; restartBlocked: boolean }) {
  const summary = session.summary
  if (!summary) return null
  return (
    <div className="mo-guided-summary">
      <p className="mo-guided-kicker"><Flag className="size-3.5" aria-hidden="true" />学习完成</p>
      <GuidedGoal goal={session.goal} />
      <div className="mo-guided-stats">
        <span className="is-mastered"><b>{summary.mastered.length}</b>掌握</span>
        <span className="is-weak"><b>{summary.weak.length}</b>需复习</span>
        <span className="is-skipped"><b>{summary.skipped.length}</b>跳过</span>
      </div>
      {summary.weak.length ? (
        <section>
          <p className="mo-nb-section-label">薄弱点</p>
          <ul className="mo-guided-weaklist">
            {summary.weak.map((item) => (
              <li key={item.concept}>
                <p><b>{item.title}</b><span className="mo-guided-concept">{item.concept.replaceAll('`', '')}</span>{item.anchors[0] ? <button type="button" className="ui-btn ui-btn--link mo-guided-anchor" onClick={() => onOpenRef(item.anchors[0])}>看代码 ↗</button> : null}</p>
                {item.misconceptions.length ? <small>易错：<InlineCode text={stripRefs(item.misconceptions[item.misconceptions.length - 1])} /></small> : item.takeaway ? <small><InlineCode text={stripRefs(item.takeaway)} /></small> : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {summary.mastered.length ? (
        <section>
          <p className="mo-nb-section-label">已掌握</p>
          <p className="mo-guided-chips">{summary.mastered.map((item) => <span key={item.concept} className="ui-tag"><Check aria-hidden="true" />{item.title || item.concept.replaceAll('`', '')}</span>)}</p>
        </section>
      ) : null}
      <div className="mo-guided-summary-actions">
        <button type="button" className="ui-btn ui-btn--primary" onClick={onReviewCards}>用记忆卡片复习{summary.review_cards ? `（再看看 ${summary.review_cards}）` : ''}</button>
        <button type="button" className="ui-btn ui-btn--secondary" onClick={onWeakQuiz}>针对薄弱点出自测题</button>
        <button type="button" className="ui-btn ui-btn--secondary" disabled={restartBlocked} onClick={onRestart}><RotateCcw aria-hidden="true" />再学一轮</button>
      </div>
    </div>
  )
}
