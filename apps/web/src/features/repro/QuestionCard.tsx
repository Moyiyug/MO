import { HelpCircle, KeyRound } from 'lucide-react'
import { useRef, useState } from 'react'

import type { ReproQuestion } from '@/api/repro'
import { shouldSubmitOnEnter } from '@/lib/editorEnter'

import { initialAnswer } from './reproView'

const TOPIC_ZH: Record<string, string> = {
  gpu: 'GPU', dataset_path: '数据集', credential: '凭据', experiment: '实验选择', scale_down: '缩小规模',
  budget: '预算', server: '服务器', other: '其他',
}


export function QuestionForm({
  questions,
  busy,
  onSubmit,
}: {
  questions: ReproQuestion[]
  busy?: boolean
  onSubmit: (answers: Record<string, string>) => void
}) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(questions.map((q) => [q.id, initialAnswer(q)])),
  )
  const set = (id: string, v: string) => setValues((prev) => ({ ...prev, [id]: v }))
  const composing = useRef(false)
  const missing = questions.some((q) => q.blocking !== false && !values[q.id]?.trim())
  return (
    <form
      className="repro-qform"
      data-testid="repro-question-form"
      onSubmit={(e) => {
        e.preventDefault()
        if (!missing && !busy && !composing.current) onSubmit(values)
      }}
    >
      {questions.map((q) => (
        <fieldset key={q.id} className="repro-qcard" data-testid="repro-question" data-kind={q.kind} data-qid={q.id}>
          <legend className="repro-qhead">
            <span className="m3-lead m3-lead--sm m3-hue-blue" aria-hidden>{q.kind === 'secret' ? <KeyRound /> : <HelpCircle />}</span>
            <span className="repro-qtitle">{q.question}</span>
            <span className="m3-badge m3-badge--primary">{TOPIC_ZH[q.topic] ?? q.topic}</span>
          </legend>
          {q.why ? <p className="repro-qwhy">{q.why}</p> : null}
          {q.command ? <pre className="repro-term repro-term--sm">{q.command}</pre> : null}
          {q.kind === 'choice' || q.kind === 'scale' ? (
            <div className="repro-qopts" role="radiogroup" aria-label={q.question}>
              {q.options.map((o) => (
                <label key={o.value} className="repro-qopt" data-selected={values[q.id] === o.value || undefined}>
                  <input type="radio" name={q.id} value={o.value} checked={values[q.id] === o.value} onChange={() => set(q.id, o.value)} />
                  <span>{o.label}</span>
                </label>
              ))}
            </div>
          ) : q.kind === 'confirm' ? (
            <div className="repro-qopts" role="radiogroup" aria-label={q.question}>
              {[['yes', '是'], ['no', '否']].map(([v, l]) => (
                <label key={v} className="repro-qopt" data-selected={values[q.id] === v || undefined}>
                  <input type="radio" name={q.id} value={v} checked={values[q.id] === v} onChange={() => set(q.id, v)} />
                  <span>{l}</span>
                </label>
              ))}
            </div>
          ) : (
            <input
              className="repro-qinput"
              type={q.kind === 'secret' ? 'password' : 'text'}
              autoComplete={q.kind === 'secret' ? 'new-password' : 'off'}
              placeholder={q.kind === 'path' ? '例如 /data/cifar10 或 D:\\datasets\\cifar10' : q.kind === 'secret' ? '只存入系统钥匙串，不写数据库与日志' : '输入回答'}
              value={values[q.id] ?? ''}
              aria-label={q.question}
              onChange={(e) => set(q.id, e.target.value)}
              onCompositionStart={() => { composing.current = true }}
              onCompositionEnd={() => { composing.current = false }}
              onKeyDown={(event) => {
                if (event.key !== 'Enter') return
                // Single-line inputs can implicitly submit a form even during IME selection.
                event.preventDefault()
                if (shouldSubmitOnEnter(event, composing.current)) event.currentTarget.form?.requestSubmit()
              }}
            />
          )}
          {q.kind === 'secret' ? <p className="repro-qwhy">凭据只保存一个钥匙串引用，Agent 看不到明文。</p> : null}
        </fieldset>
      ))}
      <div className="flex justify-end">
        <button type="submit" className="m3-btn m3-btn--filled" disabled={busy || missing} data-testid="repro-answer-submit">
          提交回答并继续
        </button>
      </div>
    </form>
  )
}
