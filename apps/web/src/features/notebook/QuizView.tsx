import { Check, RotateCcw, X } from 'lucide-react'
import { useMemo, useRef, useState, type KeyboardEvent } from 'react'

import { useConceptMastery, useNotebookNotes, useRecordMastery, useSaveNoteProgress } from '@/api/notebooks'
import { ActionFeedback } from '@/components/common/ActionFeedback'
import { Button } from '@/components/ui/button'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'
import type { NotebookNote, QuizItem } from '@/types/notebook'

import { conceptKey } from './glossary'
import { InlineCode } from './InlineCode'
import { NotebookMarkdown } from './NotebookMarkdown'
import { notebookWriteUnconfirmed } from './notebookWrites'
import type { ChunkIndex } from './useChunkIndex'
import { isCorrect } from './quizScore'

export interface QuizViewProps {
  active?: boolean
  note: NotebookNote
  chunks: ChunkIndex
  onOpenRef: (ref: string) => void
}

export function QuizView({ note, chunks, onOpenRef, active = true }: QuizViewProps) {
  const quiz = useMemo(() => note.meta?.quiz ?? [], [note.meta?.quiz])
  const saved = note.meta?.progress?.answers ?? {}
  const [answers, setAnswers] = useState<Record<string, string>>(saved)
  const [revealed, setRevealed] = useState<Record<string, boolean>>(() => Object.fromEntries(Object.keys(saved).map((k) => [k, true])))
  const [wrongOnly, setWrongOnly] = useState(false)
  const [round, setRound] = useState(0)
  const contentIdentity = JSON.stringify(quiz)
  const [answerIdentity, setAnswerIdentity] = useState(contentIdentity)
  if (answerIdentity !== contentIdentity) {
    // Progress has no content revision. Never carry old local answers onto a
    // replacement question; keep the write observers and uncertainty below.
    setAnswerIdentity(contentIdentity)
    setAnswers({})
    setRevealed({})
    setWrongOnly(false)
    setRound(value => value + 1)
  }
  const [progressRead, setProgressRead] = useState<'idle' | 'unmatched' | 'error'>('idle')
  const [masteryRead, setMasteryRead] = useState<'idle' | 'refreshed' | 'error'>('idle')
  const [pendingReset, setPendingReset] = useState(false)
  const [localOnly, setLocalOnly] = useState(false)
  const [unconfirmedConcepts, setUnconfirmedConcepts] = useState<string[]>([])
  const [skippedMastery, setSkippedMastery] = useState(false)
  const notes = useNotebookNotes(note.notebook_id, active)
  const masteryQuery = useConceptMastery(note.notebook_id, active)
  const save = useSaveNoteProgress()
  const mastery = useRecordMastery()
  const progressUnknown = save.isError && notebookWriteUnconfirmed(save.error)
  const masteryUnknown = mastery.isError && notebookWriteUnconfirmed(mastery.error)
  const writing = save.isPending || mastery.isPending
  const blocked = writing || progressUnknown || masteryUnknown || mastery.isError || pendingReset
  const progressPayload = (answers: Record<string, string>) => ({ notebookId: note.notebook_id, noteId: note.id, answers })
  const clearRound = () => {
    setAnswers({})
    setRevealed({})
    setWrongOnly(false)
    setRound((value) => value + 1)
  }
  const persist = (next: Record<string, string>, reset = false) => {
    setProgressRead('idle')
    setPendingReset(reset)
    save.mutate(progressPayload(next), { onSuccess: () => {
      if (reset) clearRound()
      setPendingReset(false)
    } })
  }
  async function rereadProgress() {
    const result = await notes.refetch()
    const latest = result.data?.find((item) => item.id === note.id)
    if (result.isError || !latest) {
      setProgressRead('error')
      return
    }
    const expected = save.variables?.answers ?? {}
    const recorded = latest.meta?.progress?.answers ?? {}
    const matches = Object.keys(expected).length === Object.keys(recorded).length &&
      Object.entries(expected).every(([key, value]) => recorded[key] === value)
    if (!matches) {
      setProgressRead('unmatched')
      return
    }
    if (pendingReset) clearRound()
    setPendingReset(false)
    save.reset()
    setProgressRead('idle')
  }
  const [masteryBaseline, setMasteryBaseline] = useState<number | null>(null)
  async function rereadMastery() {
    const result = await masteryQuery.refetch()
    if (result.isError) {
      setMasteryRead('error')
      return
    }
    const attempted = mastery.variables
    const row = result.data?.find((item) => attempted && item.concept_key === conceptKey(attempted.term))
    if (row && masteryBaseline != null && row.attempts > masteryBaseline && row.status === attempted?.status &&
      row.last_source === 'quiz' && row.last_note_id === note.id) {
      mastery.reset()
      setMasteryRead('idle')
      return
    }
    setMasteryRead('refreshed')
  }
  const answered = quiz.filter((item) => revealed[item.id])
  const right = answered.filter((item) => isCorrect(item, answers[item.id]) === true).length
  const wrongIds = new Set(answered.filter((item) => isCorrect(item, answers[item.id]) === false).map((item) => item.id))
  const visible = wrongOnly ? quiz.filter((item) => wrongIds.has(item.id)) : quiz

  const submit = (item: QuizItem, value: string) => {
    if (!active || blocked || save.isError || revealed[item.id]) return
    const next = { ...answers, [item.id]: value }
    setAnswers(next)
    setRevealed((current) => ({ ...current, [item.id]: true }))
    if (!localOnly) persist(next)
    // Quiz results feed the shared per-concept mastery (flashcards「再看看」, guided learning, weak-point weighting).
    const verdict = isCorrect(item, value)
    if (item.concept && verdict !== null && !revealed[item.id]) {
      const concept = conceptKey(item.concept)
      if (!masteryQuery.data || masteryQuery.isError || unconfirmedConcepts.includes(concept)) {
        setSkippedMastery(true)
        return
      }
      setMasteryBaseline(masteryQuery.data.find((row) => row.concept_key === concept)?.attempts ?? 0)
      setMasteryRead('idle')
      mastery.mutate({ notebookId: note.notebook_id, term: item.concept, status: verdict ? 'mastered' : 'review', source: 'quiz', note_id: note.id })
    }
  }

  return (
    <div className="mo-quiz">
      <div className="mo-quiz-bar">
        <div className="mo-quiz-progress">
          <span><b>{answered.length}</b> / {quiz.length} 已答 · 答对 {right}</span>
          <i aria-hidden="true"><i style={{ width: `${quiz.length ? (answered.length / quiz.length) * 100 : 0}%` }} /></i>
        </div>
        <div className="flex flex-wrap gap-1">
          {wrongIds.size || wrongOnly ? (
            <Button type="button" size="sm" variant={wrongOnly ? 'tint' : 'ghost'} aria-pressed={wrongOnly} onClick={() => setWrongOnly((v) => !v)}>
              只看错题（{wrongIds.size}）
            </Button>
          ) : null}
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={blocked || save.isError}
            onClick={() => { if (localOnly) clearRound(); else persist({}, true) }}
          >
            <RotateCcw aria-hidden="true" />重做
          </Button>
        </div>
      </div>
      {writing ? <ActionFeedback state="pending" description="正在保存本次学习记录。" /> : null}
      {localOnly ? <ActionFeedback state="unknown" title="前一次答题进度仍无法确认" description="本次练习继续保留在这里，后续答案仅用于本地练习。" /> : null}
      {unconfirmedConcepts.length ? <ActionFeedback state="unknown" title="部分掌握记录仍无法确认" description="这些概念的记录暂停提交，其他题目可以继续作答。" /> : null}
      {skippedMastery ? (
        <ActionFeedback state="stale" title="部分作答仅有本地反馈" description="作答时缺少可用的掌握记录，或该概念的提交仍待核对。"
          action={masteryQuery.isError ? <Button variant="outline" onClick={() => void masteryQuery.refetch()}>重新读取掌握记录</Button> : undefined} />
      ) : null}
      {save.isError ? (
        <ActionFeedback state={progressUnknown ? 'unknown' : 'submit-error'}
          title={progressUnknown ? '答题进度待核对' : '答题进度未保存'}
          description={progressRead === 'error' ? '读取答题进度失败，本地答案已保留。'
            : progressRead === 'unmatched' ? '当前保存的答案与本地进度不同，本地答案已保留。'
              : '本地答案已保留。'}
          action={progressUnknown
            ? <div className="flex flex-wrap gap-2">
                <Button type="button" variant="outline" disabled={notes.isFetching} onClick={() => void rereadProgress()}>核对答题进度</Button>
                {progressRead === 'unmatched' ? <Button type="button" variant="outline" disabled={notes.isFetching} onClick={() => {
                  setLocalOnly(true)
                  setPendingReset(false)
                  save.reset()
                }}>保留本地答案并继续</Button> : null}
              </div>
            : <div className="flex flex-wrap gap-2">
                <Button type="button" variant="outline" onClick={() => persist(pendingReset ? {} : answers, pendingReset)}>重试保存进度</Button>
                {pendingReset ? <Button type="button" variant="ghost" onClick={() => { setPendingReset(false); save.reset() }}>保留本轮答案</Button> : null}
              </div>}
        />
      ) : null}
      {mastery.isError ? (
        <ActionFeedback state={masteryUnknown ? 'unknown' : 'submit-error'}
          title={masteryUnknown ? '掌握记录待核对' : '掌握记录未保存'}
          description={masteryRead === 'error' ? '读取掌握记录失败。'
            : masteryRead === 'refreshed' ? '已读取当前掌握记录，仍无法确认这次提交。' : '本地答题反馈仍可查看。'}
          action={masteryUnknown
            ? <div className="flex flex-wrap gap-2">
                <Button type="button" variant="outline" disabled={masteryQuery.isFetching} onClick={() => void rereadMastery()}>核对掌握记录</Button>
                {masteryRead === 'refreshed' ? <Button type="button" variant="outline" disabled={masteryQuery.isFetching} onClick={() => {
                  const attempted = mastery.variables
                  if (!attempted) return
                  setUnconfirmedConcepts((items) => [...items, conceptKey(attempted.term)])
                  mastery.reset()
                }}>按已读状态继续</Button> : null}
              </div>
            : <Button type="button" variant="outline" onClick={() => {
                if (mastery.variables) mastery.mutate(mastery.variables)
              }}>重试保存掌握记录</Button>}
        />
      ) : null}
      <ol className="mo-quiz-list">
        {visible.map((item) => (
          <QuizQuestion
            key={`${round}:${item.id}`}
            index={quiz.indexOf(item) + 1}
            item={item}
            given={answers[item.id]}
            revealed={Boolean(revealed[item.id])}
            blocked={blocked || save.isError}
            onSubmit={(value) => submit(item, value)}
            chunks={chunks}
            onOpenRef={onOpenRef}
          />
        ))}
      </ol>
      {wrongOnly && visible.length === 0 ? <p className="mo-nb-muted text-sm">没有错题了。</p> : null}
    </div>
  )
}

function QuizQuestion({
  index,
  item,
  given,
  revealed,
  blocked,
  onSubmit,
  chunks,
  onOpenRef,
}: {
  index: number
  item: QuizItem
  given: string | undefined
  revealed: boolean
  blocked: boolean
  onSubmit: (value: string) => void
  chunks: ChunkIndex
  onOpenRef: (ref: string) => void
}) {
  const [draft, setDraft] = useState(given ?? '')
  const [choice, setChoice] = useState(given)
  const composing = useRef(false)
  const [order, setOrder] = useState<string[]>(() => (given && item.type === 'order' ? given.split('|') : []))
  const verdict = revealed ? isCorrect(item, given) : null
  const answerText = Array.isArray(item.answer) ? item.answer.join(' → ') : item.answer
  const typeLabel = { choice: '单选', order: '排序', fill: '填空', short: '简答' }[item.type]
  const locked = revealed || blocked
  const selectWithKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (locked) return
    const index = item.options.indexOf(choice ?? item.options[0])
    const next = event.key === 'ArrowDown' || event.key === 'ArrowRight' ? (index + 1) % item.options.length
      : event.key === 'ArrowUp' || event.key === 'ArrowLeft' ? (index - 1 + item.options.length) % item.options.length
        : event.key === 'Home' ? 0 : event.key === 'End' ? item.options.length - 1 : null
    if (next == null) return
    event.preventDefault()
    setChoice(item.options[next])
    event.currentTarget.querySelectorAll<HTMLButtonElement>('[role="radio"]')[next]?.focus()
  }
  return (
    <li className={`mo-quiz-q ${verdict === true ? 'is-right' : verdict === false ? 'is-wrong' : ''}`}>
      <p className="mo-quiz-head">
        <span>第 {index} 题</span>
        <em>{typeLabel}</em>
        {item.code_ref ? (
          <button type="button" className="ui-btn ui-btn--link mo-quiz-ref" onClick={() => onOpenRef(item.code_ref!)}>看代码 {item.code_ref} ↗</button>
        ) : null}
      </p>
      <p className="mo-quiz-text"><InlineCode text={item.question} /></p>
      {item.code ? <pre className="mo-quiz-code">{item.code}</pre> : null}
      {item.type === 'choice' ? (
        <div className="mo-quiz-options" role="radiogroup" aria-label={`第 ${index} 题选项`} onKeyDown={selectWithKey}>
          {item.options.map((option, optionIndex) => (
            <button
              key={option}
              type="button"
              role="radio"
              aria-checked={(revealed ? given : choice) === option}
              tabIndex={(choice === option || (choice == null && optionIndex === 0)) ? 0 : -1}
              aria-disabled={locked}
              className={revealed && option === item.answer ? 'is-answer' : revealed && given === option ? 'is-picked' : ''}
              onClick={() => {
                if (locked) return
                setChoice(option)
                onSubmit(option)
              }}
            >
              <span className="mo-quiz-mark" aria-hidden="true" />
              <span className="min-w-0"><InlineCode text={option} /></span>
            </button>
          ))}
        </div>
      ) : null}
      {item.type === 'order' ? (
        <div className="grid gap-2">
          <div className="mo-quiz-options">
            {item.options.filter((option) => !order.includes(option)).map((option) => (
              <button key={option} type="button" disabled={locked} onClick={() => setOrder((current) => [...current, option])}><InlineCode text={option} /></button>
            ))}
          </div>
          <p className="mo-quiz-order">{order.length ? order.map((o, i) => `${i + 1}. ${o}`).join('  →  ') : '依次点击步骤排出顺序'}</p>
          {!revealed ? (
            <div className="flex gap-2">
              <Button type="button" size="sm" disabled={locked || order.length !== item.options.length} onClick={() => onSubmit(order.join('|'))}>提交</Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => setOrder([])}>清空</Button>
            </div>
          ) : null}
        </div>
      ) : null}
      {item.type === 'fill' || item.type === 'short' ? (
        <form
          className="flex flex-wrap gap-2"
          onSubmit={(event) => event.preventDefault()}
        >
          <input
            className="mo-quiz-input"
            aria-label={`第 ${index} 题作答`}
            value={draft}
            readOnly={revealed}
            placeholder={item.type === 'fill' ? '填入缺失的代码' : '写下你的理解'}
            onChange={(event) => setDraft(event.target.value)}
            onCompositionStart={() => { composing.current = true }}
            onCompositionEnd={() => { composing.current = false }}
            onKeyDown={(event) => {
              if (!shouldSubmitOnEnter(event, composing.current)) return
              event.preventDefault()
              if (draft.trim() && !locked) onSubmit(draft.trim())
            }}
          />
          {!revealed ? <Button type="button" size="sm" disabled={locked || !draft.trim()} onClick={() => {
            if (!composing.current) onSubmit(draft.trim())
          }}>提交</Button> : null}
        </form>
      ) : null}
      {revealed ? (
        <div className="mo-quiz-explain">
          <p className="flex items-start gap-1.5 font-medium" role="status">
            {verdict === true ? <Check className="size-4 shrink-0 text-m3-on-ok" aria-hidden="true" /> : verdict === false ? <X className="size-4 shrink-0 text-m3-error" aria-hidden="true" /> : null}
            {verdict === true ? '答对了' : verdict === false ? '答错了' : '参考答案'}：<span className="font-normal"><InlineCode text={answerText} /></span>
          </p>
          <NotebookMarkdown content={item.explanation} chunks={chunks} onSourceRef={onOpenRef} className="text-sm" />
        </div>
      ) : null}
    </li>
  )
}
