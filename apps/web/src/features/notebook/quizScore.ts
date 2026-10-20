import type { QuizItem } from '@/types/notebook'

function normalize(value: string): string {
  return value.replace(/\s+/g, '').replace(/[`'"“”‘’。，,.]/g, '').toLowerCase()
}

export function isCorrect(item: QuizItem, given: string | undefined): boolean | null {
  if (given === undefined || given === '') return null
  if (item.type === 'short') return null
  if (item.type === 'order') {
    const expected = Array.isArray(item.answer) ? item.answer : [item.answer]
    return given === expected.join('|')
  }
  const expected = Array.isArray(item.answer) ? item.answer.join('') : item.answer
  return normalize(given) === normalize(expected)
}
