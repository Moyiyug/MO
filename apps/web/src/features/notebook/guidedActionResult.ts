import { MOError } from '@/api/client'
import type { GuidedActionName, GuidedSession } from '@/types/notebook'

export interface GuidedAttempt {
  before: GuidedSession
  name: GuidedActionName
  text?: string
}

function normalizeAnswer(text: string, limit: number): string {
  // Mirrors notebook_guided._s and Python's code-point slicing.
  return Array.from(text.replace(/[ \t]+/g, ' ').trim()).slice(0, limit).join('')
}

export function guidedActionRecorded(attempt: GuidedAttempt, current: GuidedSession | null): boolean {
  const { before, name } = attempt
  if (name === 'restart') return current === null
  if (!current || current.id !== before.id || current.busy) return false
  const step = current.current_step
  if (name === 'next') return step > before.current_step
  if (name === 'begin') return current.phase === 'checking' && Boolean(current.check)
  if (name === 'retry') return current.phase === (before.steps.length ? 'checking' : 'ready')
  if (name === 'skip') return step > before.current_step && current.steps[before.current_step]?.status === 'skipped'

  const text = normalizeAnswer(attempt.text ?? '', 2000)
  const isCheckInput = name === 'answer' && before.phase === 'checking'
  if (isCheckInput && /^(我懂了[，,]?\s*)?跳过[。.!！]?$/.test(text)) {
    return step > before.current_step && current.steps[before.current_step]?.status === 'skipped'
  }
  if (step !== before.current_step) return false
  const direct = name === 'reveal' || (isCheckInput && /(直接(告诉|给)我|告诉我答案|给我答案|公布答案|show me the answer|just tell me)/i.test(text))
  if (direct) return before.remediation == null && current.remediation?.reason === 'direct'
  const hint = name === 'hint' || (isCheckInput && /^(给我)?(一个|点)?提示[。.!！?？]?$/.test(text))
  if (hint) {
    return current.hint_level > before.hint_level &&
      current.feedback.length === before.feedback.length &&
      current.asides.length === before.asides.length &&
      current.hints.slice(before.hints.length).some((item) => item.level > before.hint_level) &&
      (!current.remediation || current.remediation.reason === 'hint')
  }
  const feedbackAnswer = Array.from(text).slice(0, 600).join('')
  return current.feedback.slice(before.feedback.length).some((item) => item.answer === feedbackAnswer) ||
    current.asides.slice(before.asides.length).some((item) => item.question === text)
}

const guidedErrorCopy = new Map([
  ['NO_SESSION', '没有可用的学习路线，请重新读取。'],
  ['NO_SOURCES', '请先添加并勾选至少一个来源。'],
  ['BUSY', '上一步还在生成，请稍候。'],
  ['BAD_PHASE', '学习阶段已变化，请核对路线状态。'],
  ['EMPTY', '请先填写回答。'],
])

export function guidedErrorText(error: unknown, fallback: string): string {
  return (error instanceof MOError && guidedErrorCopy.get(error.errorCode)) || fallback
}
