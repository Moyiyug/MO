import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { foldSubagents, plainSummary } from './subagentFold'
import { SubagentList } from './SubagentTimeline'

const EVENTS = [
  { kind: 'start', child_id: 'a', label: 'q1', mode: 'spawn', prompt: 'find the timeout' },
  { kind: 'tool', child_id: 'a', tool: 'grep', brief: 'timeout' },
  { kind: 'progress', child_id: 'a', step: 2 },
  { kind: 'end', child_id: 'a', stop: 'final', steps: 2, cost_usd: 0.001, prompt: 900, completion: 40, summary: 'It is 300s.' },
  { kind: 'start', child_id: 'b', label: 'q2', mode: 'fork' },
]

describe('SubagentTimeline', () => {
  it('folds events with task, step stream and summary', () => {
    const rows = foldSubagents(EVENTS)
    expect(rows[0]).toMatchObject({ task: 'find the timeout', summary: 'It is 300s.', prompt: 900, stop: 'final' })
    expect(rows[0].calls).toEqual([{ tool: 'grep', brief: 'timeout' }])
    expect(rows[1]).toMatchObject({ stop: null, mode: 'fork' })
  })
  it('rows collapse/expand and open detail', () => {
    render(<SubagentList rows={foldSubagents(EVENTS)} running />)
    expect(screen.getByText('子智能体 1/2 完成')).toBeTruthy()
    expect(screen.queryByTestId('subagent-summary')).toBeNull()
    fireEvent.click(screen.getByText('q1'))
    expect(screen.getByTestId('subagent-summary').textContent).toBe('It is 300s.')
    fireEvent.click(screen.getByLabelText('查看 q1 详情'))
    expect(screen.getByTestId('subagent-detail').textContent).toContain('find the timeout')
  })
})

describe('plainSummary', () => {
  it('strips markdown for the collapsed preview', () => {
    expect(plainSummary('## 结论\n\n`a.py` 的 **值** 是 3\n---\n```py\nx=1\n```')).toBe('结论 a.py 的 值 是 3')
  })
})
