import { describe, expect, it } from 'vitest'

import { foldSubagents } from './KernelRunsPanel'

describe('foldSubagents', () => {
  it('folds start/progress/end into one row per child', () => {
    const rows = foldSubagents([
      { kind: 'start', child_id: 'a', label: 'q1', mode: 'spawn' },
      { kind: 'start', child_id: 'b', label: 'q2', mode: 'fork' },
      { kind: 'progress', child_id: 'a', step: 2 },
      { kind: 'end', child_id: 'a', stop: 'final', steps: 3, cost_usd: 0.001, prompt: 900, completion: 40 },
    ])
    expect(rows.map((r) => [r.label, r.stop, r.steps])).toEqual([['q1', 'final', 3], ['q2', null, 0]])
    expect(rows[1].mode).toBe('fork')
  })
})
