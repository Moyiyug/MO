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
  TriangleAlert,
  X,
} from 'lucide-react'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'

import { notebookErrorText, notebookKeys, useGuided, useGuidedAction, useGuidedStart, useNotebookRunBlocked } from '@/api/notebooks'
import { BrandLoader, PhaseText, Skeleton } from '@/components/ui/loading'
import { usePhaseCycle } from '@/components/ui/usePhaseCycle'
import { Menu, type MenuItem } from '@/components/ui/menu'
import type { GuidedActionName, GuidedCode, GuidedLevel, GuidedSession, GuidedState, GuidedStep } from '@/types/notebook'

import { InlineCode } from './InlineCode'
import { GUIDED_LENS_NOTE } from './settingsWrite'
import { NotebookMarkdown } from './NotebookMarkdown'
import { codeOnFirstMention } from './notebookText'
import type { ChunkIndex } from './useChunkIndex'

export interface GuidedLearningViewProps {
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

/** 引导学习: a dedicated tutoring view (route rail + lesson + check card), driven by the server phase machine. */
export function GuidedLearningView(props: GuidedLearningViewProps) {
  const { notebookId } = props
  const guided = useGuided(notebookId)
  const action = useGuidedAction()
  const runBlocked = useNotebookRunBlocked(notebookId)
  const client = useQueryClient()
  const session = guided.data?.session ?? null
  const wasBusy = useRef<string | null>(null)
  useEffect(() => {
    // When a background job finishes, mastery (flashcards) may have changed.
    if (wasBusy.current && !session?.busy) void client.invalidateQueries({ queryKey: notebookKeys.mastery(notebookId) })
    wasBusy.current = session?.busy ?? null
  }, [session?.busy, client, notebookId])

  const act = (name: GuidedActionName, text?: string) => action.mutate({ notebookId, action: name, text })
  const error = action.isError ? notebookErrorText(action.error, '操作失败，请重试。') : session?.error ?? null

  let body: ReactNode
  if (guided.isLoading) body = <div className="mo-guided-center"><Skeleton shape="lesson" className="w-full max-w-xl" /></div>
  else if (!session) body = <StartScreen {...props} state={guided.data} runBlocked={runBlocked} initialGoal={props.initialGoal} />
  else if (session.phase === 'planning' || (session.phase === 'failed' && !session.steps.length)) body = <Planning session={session} onRetry={() => act('retry')} />
  else if (session.phase === 'ready') body = <RoutePreview session={session} onBegin={() => act('begin')} pending={action.isPending} />
  else if (session.phase === 'done') body = <Completion session={session} {...props} onRestart={() => act('restart')} />
  else body = <Learning session={session} {...props} act={act} pending={action.isPending} />

  return (
    <section className="mo-nb-chat mo-guided" aria-label="引导学习">
      <header className="mo-nb-col-head mo-guided-head">
        <h2 className="sr-only">引导学习</h2>
        {props.modeSwitch ?? <h2 aria-hidden="true">引导学习</h2>}
        {props.lensSwitch}
        {session && session.phase !== 'done' ? (
          <span className="mo-guided-goal" data-tip={session.goal} data-tip-side="bottom"><Target aria-hidden="true" /><span className="truncate">{session.goal}</span></span>
        ) : null}
        <Menu
          label="引导学习操作"
          className="ml-auto"
          items={[
            ...(session && session.phase !== 'planning'
              ? [{ key: 'restart', label: '重新开始', icon: <RotateCcw aria-hidden="true" />, disabled: Boolean(session.busy) || runBlocked, confirm: { text: '放弃当前路线，重新设定目标？', confirmLabel: '重新开始' }, onSelect: () => { if (!runBlocked) act('restart') } } satisfies MenuItem]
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
      </header>
      {error ? <p role="alert" className="mo-guided-error"><TriangleAlert className="size-3.5" aria-hidden="true" />{error}</p> : null}
      {session ? <p className="mo-guided-lens" role="note">{GUIDED_LENS_NOTE}</p> : null}
      <div className="mo-guided-body">{body}</div>
    </section>
  )
}

function StartScreen({ notebookId, enabledSources, state, runBlocked = false, initialGoal }: GuidedLearningViewProps & { state: GuidedState | undefined; runBlocked?: boolean }) {
  const start = useGuidedStart()
  const [goal, setGoal] = useState(() => (initialGoal || '').trim())
  const [level, setLevel] = useState<GuidedLevel>('mainline')
  const weak = state?.weak_concepts ?? []
  return (
    <form
      className="mo-guided-start"
      onSubmit={(event) => {
        event.preventDefault()
        if (runBlocked) return
        start.mutate({ notebookId, goal: goal.trim() || state?.suggested_goal || '', level })
      }}
    >
      <p className="mo-guided-kicker"><Sparkles className="size-3.5" aria-hidden="true" />一步一步带你读懂这个仓库</p>
      <h3>这次想学到什么程度？</h3>
      <p className="mo-guided-lead">MO 会按调用顺序排一条 4-6 步的路线。每步讲一小块（都带出处），再用一道题确认你真懂了；卡住时给三级提示。</p>
      <label className="mo-guided-field">
        <span>学习目标</span>
        <input value={goal} maxLength={400} placeholder={state?.suggested_goal || '例如：读懂 HNSW 的插入与查询流程'} onChange={(event) => setGoal(event.target.value)} />
      </label>
      <div className="mo-guided-levels" role="radiogroup" aria-label="目标程度">
        {LEVELS.map((item, index) => (
          <button key={item.level} type="button" role="radio" aria-checked={level === item.level} onClick={() => setLevel(item.level)}>
            <span className="mo-guided-level-mark" aria-hidden="true">{[0, 1, 2].map((bar) => <i key={bar} className={bar <= index ? 'is-on' : ''} />)}</span>
            <b>{item.label}</b>
            <small>{item.hint}</small>
          </button>
        ))}
      </div>
      {weak.length ? (
        <p className="mo-guided-weak">
          <span>优先安排你的薄弱概念：</span>
          {weak.slice(0, 3).map((item) => <span key={item.concept_key} className="ui-tag">{item.term.replaceAll('`', '')}</span>)}
          {weak.length > 3 ? <span className="ui-tag" data-tip={weak.slice(3).map((item) => item.term.replaceAll('`', '')).join('、')}>+{weak.length - 3}</span> : null}
        </p>
      ) : null}
      {start.isError ? <p role="alert" className="text-xs text-[var(--mo-danger)]">{notebookErrorText(start.error, '无法开始，请重试。')}</p> : null}
      <button type="submit" className="ui-btn ui-btn--primary mo-guided-cta" disabled={start.isPending || enabledSources === 0 || runBlocked}>
        {start.isPending ? <LoaderCircle className="animate-spin" aria-hidden="true" /> : <Flag aria-hidden="true" />}
        规划学习路线
      </button>
      {enabledSources === 0 ? <p className="mo-nb-muted text-xs">先在左栏添加并勾选来源（推荐一个代码仓库）。</p> : null}
    </form>
  )
}

function Planning({ session, onRetry }: { session: GuidedSession; onRetry: () => void }) {
  if (session.phase === 'failed') {
    return (
      <div className="mo-guided-center">
        <p className="mo-guided-lead">{session.error ?? '学习路线生成失败。'}</p>
        <button type="button" className="ui-btn ui-btn--primary" onClick={onRetry}><RotateCcw aria-hidden="true" />重试</button>
      </div>
    )
  }
  return <PlanningLoader />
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
      <h3>{session.goal}</h3>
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

function Rail({ session }: { session: GuidedSession }) {
  const done = session.steps.filter((step) => step.status === 'mastered' || step.status === 'weak' || step.status === 'skipped').length
  return (
    <nav className="mo-guided-rail" aria-label="学习路线">
      <p className="mo-guided-rail-head"><span>路线</span><b>{done}/{session.steps.length}</b></p>
      <div className="mo-guided-rail-bar" aria-hidden="true"><i style={{ width: `${(done / Math.max(1, session.steps.length)) * 100}%` }} /></div>
      <ol>
        {session.steps.map((step) => (
          <RailStep key={step.index} step={step} current={step.index === session.current_step} />
        ))}
      </ol>
    </nav>
  )
}

function RailStep({ step, current }: { step: GuidedStep; current: boolean }) {
  const icon = step.status === 'mastered' ? <Check className="size-3" aria-hidden="true" /> : step.status === 'weak' ? '!' : step.status === 'skipped' ? <SkipForward className="size-3" aria-hidden="true" /> : step.index + 1
  const label = { mastered: '已掌握', weak: '需复习', skipped: '已跳过', current: '进行中', pending: '未开始' }[current ? 'current' : step.status]
  return (
    <li className={`is-${current ? 'current' : step.status}`} aria-current={current ? 'step' : undefined} data-tip={`${step.concept.replaceAll('`', '')} · ${label}`}>
      <span className="mo-guided-dot">{icon}</span>
      <div>
        <b>{step.title}</b>
        <small className="sr-only">{label}</small>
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

function Learning({ session, chunks, onOpenRef, act, pending }: GuidedLearningViewProps & { session: GuidedSession; act: (name: GuidedActionName, text?: string) => void; pending: boolean }) {
  const step = session.steps[session.current_step]
  const lesson = session.lesson
  const md = (content: string, className = '') => <NotebookMarkdown content={content} chunks={chunks} onSourceRef={onOpenRef} className={`mo-msg-prose ${className}`} />
  const scroller = useRef<HTMLDivElement>(null)
  const texts = useMemo(() => {
    if (!lesson) return null
    const [conclusion, ...rest] = codeOnFirstMention([lesson.conclusion, ...lesson.points, lesson.details ?? ''])
    return { conclusion, points: rest.slice(0, lesson.points.length), details: rest[lesson.points.length] }
  }, [lesson])
  const count = session.feedback.length + session.hints.length + session.asides.length + (session.remediation ? 1 : 0)
  useEffect(() => {
    const node = scroller.current
    if (node && count) node.scrollTo?.({ top: node.scrollHeight, behavior: 'smooth' })
  }, [count, session.phase])
  return (
    <div className="mo-guided-grid">
      <Rail session={session} />
      <div ref={scroller} className="mo-guided-main">
        {session.phase === 'failed' ? (
          <div className="mo-guided-card">
            <p>{session.error ?? '这一步生成失败。'}</p>
            <button type="button" className="ui-btn ui-btn--primary" onClick={() => act('retry')}><RotateCcw aria-hidden="true" />重试这一步</button>
          </div>
        ) : null}
        {step ? (
          <p className="mo-guided-kicker" data-tip={step.concept.replaceAll('`', '')}>
            第 {session.current_step + 1}/{session.steps.length} 步 · {step.title}
          </p>
        ) : null}
        {!lesson && session.busy === 'teach' ? <LessonSkeleton /> : null}
        {lesson && texts ? (
          <article key={session.current_step} className="mo-guided-lesson" aria-label="讲解">
            <h3>{md(texts.conclusion, 'mo-guided-conclusion')}</h3>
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
        {session.check ? <CheckCard session={session} md={md} onOpenRef={onOpenRef} act={act} pending={pending} /> : null}
      </div>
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
  act: (name: GuidedActionName, text?: string) => void
  pending: boolean
}) {
  const check = session.check!
  const [draft, setDraft] = useState('')
  const busy = Boolean(session.busy) || pending
  const open = session.phase === 'checking'
  const last = session.steps.length - 1 === session.current_step
  const submit = () => {
    const text = draft.trim()
    if (!text || busy) return
    act('answer', text)
    setDraft('')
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
  return (
    <section className={`mo-guided-check ${open ? 'is-open' : ''} ${session.phase === 'answered' ? 'is-correct' : ''}`} aria-label="检查题">
      <p className="mo-guided-check-label"><CircleHelp className="size-3.5" aria-hidden="true" />检查一下{session.attempts ? ` · 已答 ${session.attempts} 次` : ''}</p>
      <p className="mo-guided-question"><InlineCode text={check.question} /></p>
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

      <form className="mo-guided-input" onSubmit={(event) => { event.preventDefault(); submit() }}>
        <textarea
          aria-label={open ? '你的回答' : '还有疑问'}
          rows={open ? 3 : 2}
          value={draft}
          disabled={busy}
          placeholder={open ? '用一两句话回答；也可以问别的问题，或输入「直接告诉我」' : '还有疑问？随便问，答完再继续'}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              submit()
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
              <button type="submit" className="ui-btn ui-btn--primary ui-btn--sm ml-auto" disabled={busy || !draft.trim()}>提交</button>
            </>
          ) : (
            <>
              <button type="submit" className="ui-btn ui-btn--ghost ui-btn--sm" disabled={busy || !draft.trim()}><MessageCircleQuestion aria-hidden="true" />提问</button>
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

function Completion({ session, onOpenRef, onReviewCards, onWeakQuiz, onRestart }: GuidedLearningViewProps & { session: GuidedSession; onRestart: () => void }) {
  const summary = session.summary
  if (!summary) return null
  return (
    <div className="mo-guided-summary">
      <p className="mo-guided-kicker"><Flag className="size-3.5" aria-hidden="true" />学习完成</p>
      <h3>{session.goal}</h3>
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
        <button type="button" className="ui-btn ui-btn--secondary" onClick={onRestart}><RotateCcw aria-hidden="true" />再学一轮</button>
      </div>
    </div>
  )
}
