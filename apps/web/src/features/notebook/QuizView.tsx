import { Check, RotateCcw, X } from 'lucide-react'
import { useMemo, useState } from 'react'

import { useRecordMastery, useSaveNoteProgress } from '@/api/notebooks'
import { Button } from '@/components/ui/button'
import type { NotebookNote, QuizItem } from '@/types/notebook'

import { InlineCode } from './InlineCode'
import { NotebookMarkdown } from './NotebookMarkdown'
import type { ChunkIndex } from './useChunkIndex'
import { isCorrect } from './quizScore'

export interface QuizViewProps {
  note: NotebookNote
  chunks: ChunkIndex
  onOpenRef: (ref: string) => void
}

export function QuizView({ note, chunks, onOpenRef }: QuizViewProps) {
  const quiz = useMemo(() => note.meta?.quiz ?? [], [note.meta?.quiz])
  const saved = note.meta?.progress?.answers ?? {}
  const [answers, setAnswers] = useState<Record<string, string>>(saved)
  const [revealed, setRevealed] = useState<Record<string, boolean>>(() => Object.fromEntries(Object.keys(saved).map((k) => [k, true])))
  const [wrongOnly, setWrongOnly] = useState(false)
  const save = useSaveNoteProgress()
  const mastery = useRecordMastery()
  const persist = (next: Record<string, string>) =>
    save.mutate({ notebookId: note.notebook_id, noteId: note.id, answers: next })
  const answered = quiz.filter((item) => revealed[item.id])
  const right = answered.filter((item) => isCorrect(item, answers[item.id]) === true).length
  const wrongIds = new Set(answered.filter((item) => isCorrect(item, answers[item.id]) === false).map((item) => item.id))
  const visible = wrongOnly ? quiz.filter((item) => wrongIds.has(item.id)) : quiz

  const submit = (item: QuizItem, value: string) => {
    const next = { ...answers, [item.id]: value }
    setAnswers(next)
    setRevealed((current) => ({ ...current, [item.id]: true }))
    persist(next)
    // Quiz results feed the shared per-concept mastery (flashcards「再看看」, guided learning, weak-point weighting).
    const verdict = isCorrect(item, value)
    if (item.concept && verdict !== null && !revealed[item.id]) {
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
        <div className="flex gap-1">
          {wrongIds.size || wrongOnly ? (
            <Button type="button" size="sm" variant={wrongOnly ? 'tint' : 'ghost'} aria-pressed={wrongOnly} onClick={() => setWrongOnly((v) => !v)}>
              只看错题（{wrongIds.size}）
            </Button>
          ) : null}
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() => {
              setAnswers({})
              setRevealed({})
              setWrongOnly(false)
              persist({})
            }}
          >
            <RotateCcw aria-hidden="true" />重做
          </Button>
        </div>
      </div>
      <ol className="mo-quiz-list">
        {visible.map((item) => (
          <QuizQuestion
            key={item.id}
            index={quiz.indexOf(item) + 1}
            item={item}
            given={answers[item.id]}
            revealed={Boolean(revealed[item.id])}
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
  onSubmit,
  chunks,
  onOpenRef,
}: {
  index: number
  item: QuizItem
  given: string | undefined
  revealed: boolean
  onSubmit: (value: string) => void
  chunks: ChunkIndex
  onOpenRef: (ref: string) => void
}) {
  const [draft, setDraft] = useState(given ?? '')
  const [order, setOrder] = useState<string[]>(() => (given && item.type === 'order' ? given.split('|') : []))
  const verdict = revealed ? isCorrect(item, given) : null
  const answerText = Array.isArray(item.answer) ? item.answer.join(' → ') : item.answer
  const typeLabel = { choice: '单选', order: '排序', fill: '填空', short: '简答' }[item.type]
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
        <div className="mo-quiz-options" role="radiogroup">
          {item.options.map((option) => (
            <button
              key={option}
              type="button"
              role="radio"
              aria-checked={given === option}
              disabled={revealed}
              className={revealed && option === item.answer ? 'is-answer' : revealed && given === option ? 'is-picked' : ''}
              onClick={() => onSubmit(option)}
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
              <button key={option} type="button" disabled={revealed} onClick={() => setOrder((current) => [...current, option])}><InlineCode text={option} /></button>
            ))}
          </div>
          <p className="mo-quiz-order">{order.length ? order.map((o, i) => `${i + 1}. ${o}`).join('  →  ') : '依次点击步骤排出顺序'}</p>
          {!revealed ? (
            <div className="flex gap-2">
              <Button type="button" size="sm" disabled={order.length !== item.options.length} onClick={() => onSubmit(order.join('|'))}>提交</Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => setOrder([])}>清空</Button>
            </div>
          ) : null}
        </div>
      ) : null}
      {item.type === 'fill' || item.type === 'short' ? (
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            if (draft.trim()) onSubmit(draft.trim())
          }}
        >
          <input
            className="mo-quiz-input"
            aria-label={`第 ${index} 题作答`}
            value={draft}
            disabled={revealed}
            placeholder={item.type === 'fill' ? '填入缺失的代码' : '写下你的理解'}
            onChange={(event) => setDraft(event.target.value)}
          />
          {!revealed ? <Button type="submit" size="sm" disabled={!draft.trim()}>提交</Button> : null}
        </form>
      ) : null}
      {revealed ? (
        <div className="mo-quiz-explain">
          <p className="flex items-center gap-1.5 font-medium">
            {verdict === true ? <Check className="size-4 text-[var(--mo-success)]" aria-hidden="true" /> : verdict === false ? <X className="size-4 text-[var(--mo-danger)]" aria-hidden="true" /> : null}
            {verdict === true ? '答对了' : verdict === false ? '答错了' : '参考答案'}：<span className="font-normal"><InlineCode text={answerText} /></span>
          </p>
          <NotebookMarkdown content={item.explanation} chunks={chunks} onSourceRef={onOpenRef} className="text-sm" />
        </div>
      ) : null}
    </li>
  )
}
