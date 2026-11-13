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

function answerAction(attempt: GuidedAttempt): 'answer' | 'skip' | 'hint' | 'reveal' {
  if (attempt.before.phase !== 'checking') return 'answer'
  const text = normalizeAnswer(attempt.text ?? '', 2000)
  if (/(直接(告诉|给)我|告诉我答案|给我答案|公布答案|show me the answer|just tell me)/i.test(text)) return 'reveal'
  if (/^(我懂了[，,]?\s*)?跳过[。.!！]?$/.test(text)) return 'skip'
  if (/^(给我)?(一个|点)?提示[。.!！?？]?$/.test(text)) return 'hint'
  return 'answer'
}

function actionKind(attempt: GuidedAttempt): GuidedActionName {
  return attempt.name === 'answer' ? answerAction(attempt) : attempt.name
}

export function repeatsGuidedAction(attempt: GuidedAttempt, next: GuidedAttempt): boolean {
  const kind = actionKind(attempt)
  if (kind !== actionKind(next)) return false
  return kind !== 'answer' || normalizeAnswer(attempt.text ?? '', 2000) === normalizeAnswer(next.text ?? '', 2000)
}

function guidedActionRecorded(attempt: GuidedAttempt, current: GuidedSession | null): boolean {
  const { before } = attempt
  const name = actionKind(attempt)
  if (name === 'restart') return current === null
  if (!current || current.id !== before.id || current.busy) return false
  const step = current.current_step
  if (name === 'next') return step > before.current_step
  if (name === 'begin') return current.phase === 'checking' && Boolean(current.check)
  if (name === 'retry') return current.phase === (before.steps.length ? 'checking' : 'ready')
  if (name === 'skip') return step > before.current_step && current.steps[before.current_step]?.status === 'skipped'

  if (step !== before.current_step) return false
  if (name === 'reveal') return before.remediation == null && current.remediation?.reason === 'direct'
  if (name === 'hint') {
    return current.hint_level > before.hint_level &&
      current.feedback.length === before.feedback.length &&
      current.asides.length === before.asides.length &&
      current.hints.slice(before.hints.length).some((item) => item.level > before.hint_level) &&
      (!current.remediation || current.remediation.reason === 'hint')
  }
  const text = normalizeAnswer(attempt.text ?? '', 2000)
  const feedbackAnswer = Array.from(text).slice(0, 600).join('')
  return current.feedback.slice(before.feedback.length).some((item) => item.answer === feedbackAnswer) ||
    current.asides.slice(before.asides.length).some((item) => item.question === text)
}

const jobFailure = {
  plan: '学习路线生成失败，请重试。',
  teach: '这一步的讲解生成失败，请重试。',
  grade: '批改失败，请再提交一次。',
  aside: '这个问题暂时没答上来，请再问一次。',
  hint: '提示生成失败，请再点一次。',
  reveal: '答案整理失败，请再点一次。',
}

const sharedJobFailures = new Set([
  '上一步被中断，请重试。',
  '这一轮记录的关注视角无法识别，已停止生成。',
  '模型账户余额不足，请充值后重试。',
  '模型服务认证失败（API Key 无效或无权限），请检查配置后重试。',
])

export function guidedActionOutcome(attempt: GuidedAttempt, current: GuidedSession | null): 'recorded' | 'failed' | 'unknown' {
  // A grade can be committed before its follow-up hint or explanation fails.
  if (guidedActionRecorded(attempt, current)) return 'recorded'
  const { before } = attempt
  if (!current?.error || current.busy || current.id !== before.id || current.current_step !== before.current_step ||
    !(Date.parse(current.updated_at) > Date.parse(before.updated_at))) return 'unknown'

  const kind = actionKind(attempt)
  let job: keyof typeof jobFailure
  if (kind === 'answer') job = before.phase === 'checking' ? 'grade' : 'aside'
  else if (kind === 'hint' || kind === 'reveal') job = kind
  else if (kind === 'begin' || kind === 'retry') job = before.steps.length ? 'teach' : 'plan'
  else return 'unknown'

  if (current.phase !== (job === 'teach' || job === 'plan' ? 'failed' : before.phase) ||
    current.feedback.length !== before.feedback.length || current.asides.length !== before.asides.length ||
    current.hints.length !== before.hints.length || current.hint_level !== before.hint_level) return 'unknown'
  return current.error === jobFailure[job] || sharedJobFailures.has(current.error) ? 'failed' : 'unknown'
}

export function recordedAnswerErrorCopy(error: string): string {
  return error === jobFailure.grade ? '后续提示或讲解未完成。已保留本次答题反馈。' : error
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
