import type { CheckpointResult, MapNode } from '@/types/proposal'

export function persistedResult(node: MapNode): CheckpointResult | null {
  const key = node.question.answer_index
  if (!node.attempts || node.status === 'untested' || key === undefined) return null
  const mine = node.last_answer
  return {
    node_id: node.id,
    correct: mine === key,
    status: node.status,
    answer_index: key,
    explain: node.question.explain ?? '',
    your_answer: mine === null || mine === undefined ? null : node.question.options[mine] ?? null,
    correct_answer: node.question.options[key] ?? '',
  }
}
