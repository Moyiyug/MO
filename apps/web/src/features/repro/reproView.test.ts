import { describe, expect, it } from 'vitest'

import type { ReproQuestion, ReproTimelineItem } from '@/api/repro'

import { argSummary, buildLog, callError, callOutcome, collapseSteps, initialAnswer, stageStates, stepError, stepsByStage } from './reproView'

describe('repro view helpers', () => {
  it('retains every repeated step and its own observed value', () => {
    const first = { id: 'early', seq: 1, stage: 'experiment', kind: 'command', command: 'python compare.py', status: 'verified' as const, started: 0, metrics: { recall: 80 } }
    const second = { ...first, id: 'late', seq: 2, metrics: { recall: 90 } }
    const groups = collapseSteps([first, second])
    expect(groups).toHaveLength(1)
    expect(groups[0].steps).toEqual([first, second])
  })
  it('folds reasoning and tool calls, keeps final text open', () => {
    const tl: ReproTimelineItem[] = [
      { type: 'stage', stage: 'plan', stage_zh: '读懂仓库', note: '', ts: 1 },
      { type: 'assistant', text: '', reasoning: '先看 README', tool_calls: [{ id: 'c1', name: 'repo_plan', args: '{}' }], ts: 2 },
      { type: 'tool', call_id: 'c1', name: 'repo_plan', result: '{"readme":"x"}', ts: 3 },
      { type: 'assistant', text: '计划好了', tool_calls: [], ts: 4 },
    ]
    const b = buildLog(tl)
    expect(b.map((x) => x.kind)).toEqual(['stage', 'process', 'text'])
    const proc = b[1] as Extract<(typeof b)[number], { kind: 'process' }>
    expect(proc.calls[0].result).toContain('readme')
    expect(proc.reasoning).toEqual(['先看 README'])
  })

  it('marks stages', () => {
    const s = stageStates({ stage: 'setup', visited: ['intake', 'plan', 'setup'], status: 'running', mode: 'reproduce' })
    expect(s.plan).toBe('done')
    expect(s.probe).toBe('skipped')
    expect(s.setup).toBe('active')
    expect(s.report).toBe('todo')
    const f = stageStates({ stage: 'experiment', visited: ['experiment'], status: 'done', mode: 'reproduce' })
    expect(f.experiment).toBe('warn') // finished: never a spinner; no verified step -> not a green check
  })

  it('groups steps and summarizes args', () => {
    expect(Object.keys(stepsByStage([{ id: 'a', seq: 1, stage: 'smoke', kind: 'cmd', command: 'x', status: 'verified', started: 0 }]))).toEqual(['smoke'])
    expect(argSummary('run_and_verify', '{"cmd":"python train.py"}')).toBe('python train.py')
    expect(argSummary('ask_user', '{"cards":[{},{}]}')).toBe('2 个问题')
    expect(argSummary('x', '{"cmd":')).toBe('')
  })

  it('defaults answers per card kind', () => {
    const base = { id: 'q', topic: 'other' as const, question: '?', options: [{ value: 'a', label: 'A' }], round: 1, answer: null }
    expect(initialAnswer({ ...base, kind: 'choice' } as ReproQuestion)).toBe('a')
    expect(initialAnswer({ ...base, kind: 'confirm' } as ReproQuestion)).toBe('yes')
    expect(initialAnswer({ ...base, kind: 'secret' } as ReproQuestion)).toBe('')
    expect(initialAnswer({ ...base, kind: 'scale', default: 'b' } as ReproQuestion)).toBe('')
  })
})

describe('windows failure display', () => {
  const st = (id: string, status: 'failed' | 'verified', tail = '', command = 'uv venv .venv -p 3.11', stage = 'setup') =>
    ({ id, seq: 0, stage, kind: 'command', command, status, tail, started: 0 })
  it('stage with only failed steps is failed, not done', () => {
    const run = { stage: 'smoke', visited: ['intake', 'plan', 'setup'], status: 'running', mode: 'repro',
      steps: [st('a', 'failed', 'x'), st('b', 'failed', 'x'), st('c', 'verified', '', 'ls', 'plan')] }
    const s = stageStates(run as never)
    expect(s.setup).toBe('failed')
    expect(s.plan).toBe('done')
    expect(s.intake).toBe('done')
  })
  it('collapses identical failing steps and surfaces the error line', () => {
    const tail = 'Using CPython\nerror: Failed to create temp dir: Access is denied. (os error 5)\n'
    const g = collapseSteps([st('1', 'failed', tail), st('2', 'failed', tail), st('3', 'failed', tail),
      st('4', 'failed', 'other'), st('5', 'verified', '', 'python -m venv .venv')])
    expect(g.map((x) => x.count)).toEqual([3, 1, 1])
    expect(g[0].error).toContain('Access is denied')
    expect(stepError(st('9', 'verified', 'error'))).toBe('')
  })
})

describe('stage warn state', () => {
  it('command stage visited without a verified step is warn; outcome code shown when tail empty', () => {
    const run = { stage: 'experiment', visited: ['intake', 'plan', 'probe', 'setup', 'smoke'], status: 'running', mode: 'repro',
      steps: [{ id: 'a', seq: 0, stage: 'setup', kind: 'command', command: 'x', status: 'verified', started: 0 }] }
    const s = stageStates(run as never)
    expect(s.setup).toBe('done')
    expect(s.smoke).toBe('warn')
    expect(s.probe).toBe('done')
    expect(stepError({ id: 'b', seq: 0, stage: 'setup', kind: 'command', command: 'x', status: 'failed', started: 0,
      outcome: 'SANDBOX_RUNNER_FAILED' } as never)).toBe('SANDBOX_RUNNER_FAILED')
  })
})

describe('windows retest 2: stage states after a blocked run', () => {
  const st = (stage: string, status: 'failed' | 'verified', kind = 'bash') =>
    ({ id: stage + status, seq: 0, stage, kind, command: 'ls', status, tail: 'SANDBOX_RUNNER_FAILED: x', started: 0 })
  it('plan with only failed bash steps is red', () => {
    const run = { stage: 'setup', visited: ['intake', 'plan', 'setup'], status: 'running', mode: 'reproduce',
      steps: [st('plan', 'failed'), st('plan', 'failed')] }
    expect(stageStates(run as never).plan).toBe('failed')
  })
  it('blocked run stopping at probe with every command failed: probe is warn, not done', () => {
    const run = { stage: 'probe', visited: ['intake', 'plan', 'probe'], status: 'done', verdict: 'blocked', mode: 'reproduce',
      steps: [st('plan', 'failed', 'command')] }
    const s = stageStates(run as never)
    expect(s.probe).toBe('warn')
    expect(s.plan).toBe('failed')
  })
  it('a reproduced run keeps its last stage green', () => {
    const run = { stage: 'probe', visited: ['intake', 'plan', 'probe'], status: 'done', verdict: 'reproduced', mode: 'reproduce',
      steps: [] }
    expect(stageStates(run as never).probe).toBe('done')
  })
})

describe('callOutcome / toolMix', () => {
  it('uses verification instead of the process exit code', () => {
    expect(callOutcome(JSON.stringify({ verified: false, exit_code: 0, outcome: 'ok', checks: { regex: false } }))).toBe('failed')
    expect(callOutcome(JSON.stringify({ verified: true, exit_code: 3, outcome: 'failed' }))).toBe('ok')
    expect(callOutcome(JSON.stringify({ outcome: 'timeout', exit_code: 0 }))).toBe('failed')
    expect(callError(JSON.stringify({ verified: false, checks: { regex: false } }))).toContain('regex')
    expect(argSummary('run_and_verify', JSON.stringify({ argv: ['python', 'train.py'] }))).toBe('python train.py')
  })
  it('classifies results', async () => {
    const { callOutcome, toolMix } = await import('./reproView')
    expect(callOutcome(undefined)).toBe('running')
    expect(callOutcome('data\nREADME.md')).toBe('ok')
    expect(callOutcome('{"ok": false, "code": "INFRA_BROKEN"}')).toBe('failed')
    expect(callOutcome('exit_code: 2\nboom')).toBe('failed')
    expect(callOutcome('exit_code: 0')).toBe('ok')
    // Windows retest3: sys.exit(3) with expect.exit_code=3 is a verified success, not a red ✗
    expect(callOutcome('{"verified": true, "checks": {"exit_code": true}, "exit_code": 3, "outcome": "failed"}')).toBe('ok')
    expect(callOutcome('{"verified": false, "checks": {"exit_code": false}, "exit_code": 3, "outcome": "failed"}')).toBe('failed')
    expect(toolMix([{ name: 'bash' }, { name: 'read' }, { name: 'bash' }])).toEqual([{ name: 'bash', count: 2 }, { name: 'read', count: 1 }])
  })
})

describe('P3/P5 call rows', () => {
  it('prefers the model description as the label', () => {
    expect(argSummary('bash', JSON.stringify({ description: 'List files', command: 'Get-ChildItem' }))).toBe('List files')
    expect(argSummary('bash', JSON.stringify({ command: 'ls' }))).toBe('ls')
  })
  it('extracts the first error line', () => {
    expect(callError(JSON.stringify({ error: { code: 'INFRA_BROKEN', message: 'boom\nmore' } }))).toBe('INFRA_BROKEN: boom')
    expect(callError(JSON.stringify({ exit_code: 1, stderr: '\n  Traceback x\nline2' }))).toBe('Traceback x')
    expect(callError(undefined)).toBe('')
  })
})
it('renders persisted assistant notes when raw tool calls were removed', () => {
  const blocks = buildLog([{ type: 'assistant', text: '已保存结论', ts: 1 } as ReproTimelineItem])
  expect(blocks).toEqual([{ kind: 'text', text: '已保存结论', ts: 1 }])
})
