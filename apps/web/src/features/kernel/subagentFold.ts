import type { KernelSubagentEvent } from '@/api/kernel'

export interface ChildStep {
  tool: string
  brief: string
}

export interface ChildRow {
  child_id: string
  label: string
  mode: string
  steps: number
  stop: string | null
  cost: number | null
  prompt: number | null
  completion: number | null
  task: string
  calls: ChildStep[]
  summary: string
}

/** Folds start/progress/tool/end events into one row per child, in start order. */
export function foldSubagents(events: KernelSubagentEvent[]): ChildRow[] {
  const rows = new Map<string, ChildRow>()
  for (const e of events) {
    const row = rows.get(e.child_id) ?? {
      child_id: e.child_id, label: e.label ?? e.child_id.slice(0, 8), mode: e.mode ?? 'spawn',
      steps: 0, stop: null, cost: null, prompt: null, completion: null, task: '', calls: [], summary: '',
    }
    if (e.kind === 'start') {
      row.label = e.label ?? row.label
      row.mode = e.mode ?? row.mode
      if (typeof e.prompt === 'string') row.task = e.prompt
    }
    if (e.kind === 'progress' && e.step) row.steps = Math.max(row.steps, e.step)
    if (e.kind === 'tool' && e.tool) row.calls = [...row.calls, { tool: e.tool, brief: e.brief ?? '' }]
    if (e.kind === 'end') {
      row.stop = e.stop ?? 'final'
      row.steps = e.steps ?? row.steps
      row.cost = e.cost_usd ?? null
      row.prompt = typeof e.prompt === 'number' ? e.prompt : null
      row.completion = e.completion ?? null
      row.summary = e.summary ?? ''
    }
    rows.set(e.child_id, row)
  }
  return [...rows.values()]
}

/** Collapsed rows show plain prose: drop markdown headings, fences, rules and emphasis marks. */
export function plainSummary(md: string) {
  return md
    .replace(/```[\s\S]*?```/g, ' ')
    .split('\n')
    .map((l) => l.replace(/^\s{0,3}(#{1,6}\s+|[-*]\s+|>\s*|\|)/, '').replace(/[*_`]/g, '').trim())
    .filter((l) => l && !/^[-|:\s]+$/.test(l))
    .join(' ')
}
