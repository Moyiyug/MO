import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'

import type { ResearchExperiment, StudyResult } from '@/types/researchWorkspace'
import { ResearchComparison } from './ResearchResult'
import { ResearchStudyCard } from './ResearchStudyCard'

const result: StudyResult = {
  domain: 'bandit', purpose: 'evaluation', metric: 'reward', unit: '奖励', protocol_hash: 'protocol', repeats: 4,
  axis_label: '轮次', elapsed_seconds: 1,
  methods: [{ id: 'cumulative_epsilon', label: '全历史', mean: 10, sd: 1, interval_95_approx: [9, 11] },
    { id: 'fixed_window', label: '固定窗口', mean: 12, sd: 1, interval_95_approx: [11, 13] }],
  samples: [], comparison: { delta: 2, interval_95_approx: [1, 3], outcome: 'favors_variant', summary: '观测结果', scope: '合成设定', nominal_target: null },
  evidence: { step_id: 'step-1', stream: 'stdout', sha256: 'hash' }, evidence_line: 7,
}

const experiment: ResearchExperiment = {
  id: 'experiment', status: 'done', revision: 1, created_at: '', versions: [{
    revision: 1, spec: { domain: 'bandit', title: '多臂老虎机', question: '窗口是否有助于适应？',
      baseline: 'cumulative_epsilon', method: 'fixed_window', purpose: 'evaluation', settings: { seed: 42 } },
    review: { blockers: [], choices: [], methods: {}, settings: {}, settings_labels: {}, holdout_note: '',
      conditions: { environment: '', ordering: '', feedback: '', held_constant: '', limitation: '' } },
    preparation: null, research_version: 1, message_id: null, differences: {}, runs: [{
      id: 'run-1', attempt: 1, status: 'done', plan_version: 1, plan_hash: 'plan', blockers: [], stage: 'report',
      command: [], command_seconds: 35, preflight_seconds: 15, can_recover: false, can_cancel: false,
      active_seconds: 1, evidence_missing: false, result,
    }],
  }],
}

it('opens the verified evidence line from result and comparison cards', () => {
  const version = experiment.versions[0]
  const second = { ...experiment, id: 'experiment-2', versions: [{ ...version, runs: [{ ...version.runs[0], id: 'run-2' }] }] }
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}>
    <ResearchStudyCard cid="research" experiment={experiment} examples={[]} archived={false} limitReached={false} />
    <ResearchComparison experiments={[experiment, second]} />
  </QueryClientProvider></MemoryRouter>)
  expect(screen.getAllByRole('link', { name: /查看证据/ }).map(link => link.getAttribute('href'))).toEqual([
    '/repro/run-1#repro-step-step-1-stdout-line-7', '/repro/run-1#repro-step-step-1-stdout-line-7',
    '/repro/run-2#repro-step-step-1-stdout-line-7',
  ])
})

it('asks for a beginner explanation of the selected completed run', () => {
  const onAsk = vi.fn()
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}>
    <ResearchStudyCard cid="research" experiment={experiment} examples={[]} archived={false} limitReached={false} onAsk={onAsk} />
  </QueryClientProvider></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'AI 解读结果' }))
  expect(onAsk).toHaveBeenCalledWith(expect.stringMatching(/^本轮只讨论已有结果。\n运行 ID：run-1/))
  expect(onAsk).toHaveBeenCalledWith(expect.stringContaining('这次还不能判断什么'))
})

it('lets the reader observe a measured point and send their own interpretation', () => {
  const onAsk = vi.fn()
  const run = experiment.versions[0].runs[0]
  const measured = { ...result, change_point: 2,
    samples: [{ x: 2, values: { cumulative_epsilon: 5, fixed_window: 6 } }, { x: 4, values: { cumulative_epsilon: 10, fixed_window: 12 } }] }
  const withChart = { ...experiment, versions: [{ ...experiment.versions[0], runs: [{ ...run, result: measured }] }] }
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}>
    <ResearchStudyCard cid="research" experiment={withChart} examples={[]} archived={false} limitReached={false} onAsk={onAsk} />
  </QueryClientProvider></MemoryRouter>)

  expect(screen.getByText(/沿着图上的突变标记/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '写下我的观察' }))
  const input = screen.getByRole('textbox', { name: '我的观察' })
  expect(onAsk).not.toHaveBeenCalled()
  expect(screen.getByRole('button', { name: '带着观察讨论' })).toBeDisabled()
  fireEvent.change(input, { target: { value: '我看到两条线的间距变大了。' } })
  fireEvent.click(screen.getByRole('button', { name: '带着观察讨论' }))
  expect(onAsk).toHaveBeenCalledOnce()
  expect(onAsk).toHaveBeenCalledWith(expect.stringMatching(/^本轮只讨论已有结果。\n运行 ID：run-1[\s\S]*我看到两条线的间距变大了。$/))
  fireEvent.click(screen.getByRole('button', { name: '这个数据点怎么看' }))
  expect(onAsk).toHaveBeenLastCalledWith(expect.stringContaining('运行 ID：run-1\n数据点 x：4\n'))
})

it('asks for protocol differences when two results are not comparable', () => {
  const onAsk = vi.fn()
  const version = experiment.versions[0]
  const second = { ...experiment, id: 'experiment-2', versions: [{ ...version, runs: [{ ...version.runs[0],
    id: 'run-2', result: { ...result, protocol_hash: 'another-protocol' },
  }] }] }
  render(<MemoryRouter><ResearchComparison experiments={[experiment, second]} onAsk={onAsk} /></MemoryRouter>)
  expect(screen.getByRole('status')).toHaveTextContent('评估协议不同')
  fireEvent.click(screen.getByRole('button', { name: '请 AI 解释条件差异' }))
  expect(onAsk).toHaveBeenCalledWith(expect.stringMatching(/^本轮只讨论已有结果。\n运行 ID：run-1、run-2[\s\S]*分别解释各自的观测/))
})

it('lets the user discuss the trade-off in a proposed setup before preparing execution', () => {
  const onAsk = vi.fn()
  const version = experiment.versions[0]
  const candidate = { ...experiment, versions: [{ ...version, runs: [], spec: { ...version.spec,
    rationale: '先用小规模探索，确认比较流程后再考虑增加次数。' } }] }
  render(<MemoryRouter><QueryClientProvider client={new QueryClient()}>
    <ResearchStudyCard cid="research" experiment={candidate} examples={[]} archived={false} limitReached={false} onAsk={onAsk} />
  </QueryClientProvider></MemoryRouter>)

  expect(screen.getByText(/先用小规模探索/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '讨论这份方案' }))
  expect(onAsk).toHaveBeenCalledWith(expect.stringContaining('本轮先讨论方案，不修改提案'))
  expect(onAsk).toHaveBeenCalledWith(expect.stringContaining('先用小规模探索'))
  expect(screen.getByRole('button', { name: '准备执行方案' })).toBeEnabled()
})

it('starts the next revision as exploration after showing a held-out result', () => {
  const scroll = HTMLElement.prototype.scrollIntoView
  HTMLElement.prototype.scrollIntoView = vi.fn()
  try {
    render(<MemoryRouter><QueryClientProvider client={new QueryClient()}>
      <ResearchStudyCard cid="research" experiment={experiment} examples={[]} archived={false} limitReached={false} />
    </QueryClientProvider></MemoryRouter>)
    fireEvent.click(screen.getByRole('button', { name: '探索并验证新改动' }))
    expect(screen.getByRole('combobox', { name: '运行用途' })).toHaveValue('exploration')
  } finally {
    HTMLElement.prototype.scrollIntoView = scroll
  }
})
