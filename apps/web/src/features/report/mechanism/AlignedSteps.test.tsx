import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { MechanismExplainer, MechanismStep } from '@/types'

import { AlignedSteps } from './AlignedSteps'

function step(stepId: string, title: string): MechanismStep {
  return {
    step_id: stepId, order: 1, phase: 'query', title, what: title, inputs: [], outputs: [], why: '', params: [],
    locations: [{ path: `${stepId}.h`, start_line: 1, end_line: 1, symbol: null, language: 'cpp' }],
    evidence_ids: [], status: 'confirmed', note: null,
  }
}

function repo(name: string, steps: MechanismStep[]) {
  return {
    source_uri: name, repo_name: name, snapshot_ref: null, languages: ['cpp'], binding_kind: 'pybind11' as const,
    one_line: null, signature_map: '', paths: [{
      path_id: 'query', phase: 'query' as const, title: name,
      entry: { path: 'entry.py', start_line: 1, end_line: 1, symbol: null, language: 'python' as const },
      steps, edges: [], analogy: null, uncovered: [],
    }],
    params: [], highlights: [], misconceptions: [],
    coverage: { files_read: 0, functions_traced: 0, llm_calls: 0, cost_tokens: { prompt: 0, completion: 0 }, capped: false },
    status: 'ok' as const, skip_reason: null,
  }
}

describe('AlignedSteps', () => {
  it('renders a pair of cards and a placeholder when one side is missing', () => {
    const m: MechanismExplainer = {
      schema_version: 'mechanism-v1',
      generated_at: null,
      repos: [repo('hnswlib', [step('h1', '选择入口层'), step('h2', '沿图向下走')]), repo('Annoy', [step('a1', '进入随机树')])],
      alignments: [{ phase: 'query', step_pairs: [['h1', 'a1'], ['h2', null]], note: '查询粒度可能不一致' }],
    }
    const { container } = render(<AlignedSteps m={m} phase="query" />)

    expect(screen.getByText('查询粒度可能不一致')).toBeInTheDocument()
    expect(container.querySelectorAll('.mo-mech-align[data-cols="2"]')).toHaveLength(2)
    expect(screen.getByRole('heading', { name: /选择入口层/ })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /进入随机树/ })).toBeInTheDocument()
    expect(screen.getByText('该仓库在这一步没有对应的实现，或没有追踪到')).toBeInTheDocument()
  })

  it('renders a single column for one repository', () => {
    const m: MechanismExplainer = {
      schema_version: 'mechanism-v1',
      generated_at: null,
      repos: [repo('faiss', [step('f1', '训练中心'), step('f2', '写入倒排')])],
      alignments: [],
    }
    const { container } = render(<AlignedSteps m={m} phase="query" />)

    expect(container.querySelector('.mo-mech-align')).toHaveAttribute('data-cols', '1')
    expect(screen.getByRole('heading', { name: /训练中心/ })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /写入倒排/ })).toBeInTheDocument()
    expect(screen.queryByText('该仓库在这一步没有对应的实现，或没有追踪到')).not.toBeInTheDocument()
  })
})
