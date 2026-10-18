import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { RepoMechanism } from '@/types'

import { InsightCards } from './InsightCards'

function repo(): RepoMechanism {
  return {
    source_uri: 'https://example.com/hnswlib',
    repo_name: 'hnswlib',
    snapshot_ref: null,
    languages: ['cpp'],
    binding_kind: 'pybind11',
    one_line: null,
    signature_map: '',
    paths: [{
      path_id: 'query',
      phase: 'query',
      title: '查询',
      entry: { path: 'hnswalg.h', start_line: 1, end_line: 1, symbol: null, language: 'cpp' },
      steps: [{
        step_id: 'h2', order: 2, phase: 'query', title: '沿图向下走', what: '走', inputs: [], outputs: [], why: '', params: [],
        locations: [{ path: 'hnswalg.h', start_line: 2, end_line: 2, symbol: null, language: 'cpp' }],
        evidence_ids: [], status: 'confirmed', note: null,
      }],
      edges: [], analogy: null, uncovered: [],
    }],
    params: [],
    highlights: [
      { title: '分层缩小范围', explanation: '先在上层找入口，再逐层下降。', step_ids: ['h2'], evidence_ids: [] },
      { title: '第二点', explanation: '第二条。', step_ids: ['h2'], evidence_ids: [] },
      { title: '第三点', explanation: '第三条。', step_ids: ['h2'], evidence_ids: [] },
      { title: '第四点不应出现', explanation: '超出三张。', step_ids: ['h2'], evidence_ids: [] },
    ],
    misconceptions: [{ wrong: '每一步都要算完全图', right: '只看当前层的邻居', step_ids: ['h2'] }],
    coverage: { files_read: 1, functions_traced: 1, llm_calls: 0, cost_tokens: { prompt: 0, completion: 0 }, capped: false },
    status: 'ok',
    skip_reason: null,
  }
}

describe('InsightCards', () => {
  it('shows at most three highlights and pairs each misconception', () => {
    render(<InsightCards repo={repo()} />)

    expect(screen.getByText('分层缩小范围')).toBeInTheDocument()
    expect(screen.getByText('先在上层找入口，再逐层下降。')).toBeInTheDocument()
    expect(screen.getAllByRole('link', { name: '见第 2 步' })).toHaveLength(3)
    expect(screen.queryByText('第四点不应出现')).not.toBeInTheDocument()
    expect(screen.getByText('常见误解')).toBeInTheDocument()
    expect(screen.getByText('每一步都要算完全图')).toBeInTheDocument()
    expect(screen.getByText('实际上')).toBeInTheDocument()
    expect(screen.getByText('只看当前层的邻居')).toBeInTheDocument()
  })

  it('renders backticks in misconceptions as inline code', () => {
    const value = repo()
    value.misconceptions = [{ wrong: '会调用 `build_targets` 两次', right: '只在 `forward` 里调用', step_ids: ['h2'] }]
    const { container } = render(<InsightCards repo={value} />)
    expect([...container.querySelectorAll('code')].map((node) => node.textContent)).toEqual(['build_targets', 'forward'])
    expect(container.textContent).not.toContain('`')
  })
})
