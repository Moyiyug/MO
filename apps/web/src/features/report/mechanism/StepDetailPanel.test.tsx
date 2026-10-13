import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'

import type { FigureCell, FigureRow, MechanismExplainer, MechanismFigure, MechanismStep, MechanismStepStatus } from '@/types'
import { hnswLikeFigure } from '@/test/fixtures/mechanismFigure'

import { StepDetailPanel } from './StepDetailPanel'

function miniStep(stepId: string, title: string, status: MechanismStepStatus = 'confirmed', language: MechanismStep['locations'][number]['language'] = 'cpp'): MechanismStep {
  return {
    step_id: stepId, order: 1, phase: 'query', title, what: `${title}的工作`, inputs: [], outputs: [], why: '因为要先完成这一步', params: [],
    locations: [{ path: `${stepId}.h`, start_line: 1, end_line: 2, symbol: null, language }],
    evidence_ids: [], status, note: null,
  }
}

function explainer(): MechanismExplainer {
  const repo = (name: string, steps: MechanismStep[]) => ({
    source_uri: name, repo_name: name, snapshot_ref: null, languages: ['cpp'], binding_kind: 'pybind11' as const,
    one_line: null, signature_map: '', paths: [{
      path_id: 'query', phase: 'query' as const, title: name,
      entry: { path: `${name}/entry.py`, start_line: 1, end_line: 1, symbol: null, language: 'python' as const },
      steps, edges: [], analogy: null, uncovered: [],
    }],
    params: [], highlights: [], misconceptions: [],
    coverage: { files_read: 1, functions_traced: 1, llm_calls: 0, cost_tokens: { prompt: 0, completion: 0 }, capped: false },
    status: 'ok' as const, skip_reason: null,
  })
  return {
    schema_version: 'mechanism-v1',
    generated_at: null,
    alignments: [],
    repos: [
      repo('hnswlib', [miniStep('h1', '选择入口层'), miniStep('h2', '沿图向下走'), miniStep('h3', '收集近邻')]),
      repo('Annoy', [miniStep('a1', '进入随机树'), miniStep('a3', '返回近邻')]),
    ],
  }
}

function cell(stepId: string, status: MechanismStepStatus, repoIndex: number): FigureCell {
  return { step_id: stepId, repo_index: repoIndex, order: 1, lines: [stepId], status, x: 0, y: 0, w: 10, h: 10 }
}

function row(diff: boolean, cells: Array<FigureCell | null>): FigureRow {
  return { index: 0, y: 0, h: 10, diff, cells }
}

function figure(rows: FigureRow[]): MechanismFigure {
  return {
    phase: 'query',
    svg: '',
    layout: { ...hnswLikeFigure.layout, rows, columns: ['左', '右'] },
  }
}

describe('StepDetailPanel', () => {
  it('prompts to pick a step when nothing is selected', () => {
    render(<StepDetailPanel m={explainer()} figure={hnswLikeFigure} selectedStepId={null} onClose={() => undefined} />)
    expect(screen.getByText('点击图中任一步，查看讲解和代码位置')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '展开全部步骤' })).toBeInTheDocument()
  })

  it('shows both cards on the selected row', () => {
    render(<StepDetailPanel m={explainer()} figure={hnswLikeFigure} selectedStepId="h1" onClose={() => undefined} />)
    expect(screen.getByRole('heading', { name: /选择入口层/ })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: /进入随机树/ })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '第 1 行 · 图 4-1' })).toBeInTheDocument()
  })

  it('uses a placeholder when the other side has no step', () => {
    render(<StepDetailPanel m={explainer()} figure={hnswLikeFigure} selectedStepId="h2" onClose={() => undefined} />)
    expect(screen.getByRole('heading', { name: /沿图向下走/ })).toBeInTheDocument()
    expect(screen.getByText('该仓库在这一步没有对应的实现，或没有追踪到')).toBeInTheDocument()
    expect(screen.getByText('只有一边有这一步')).toBeInTheDocument()
  })

  it('names a status difference and a language difference', () => {
    const value = explainer()
    value.repos[0].paths[0].steps.push(miniStep('left', '左步', 'confirmed', 'cpp'))
    value.repos[1].paths[0].steps.push(miniStep('right', '右步', 'unconfirmed', 'python'))
    render(<StepDetailPanel m={value} figure={figure([row(true, [cell('left', 'confirmed', 0), cell('right', 'unconfirmed', 1)])])} selectedStepId="left" onClose={() => undefined} />)
    expect(screen.getByText('确认程度不同，实现语言不同')).toBeInTheDocument()
  })

  it('returns focus to the figure step after close', async () => {
    function Harness() {
      const [selected, setSelected] = useState<string | null>('h1')
      return <>
        <button type="button" data-step-id="h1">图中步骤</button>
        <StepDetailPanel m={explainer()} figure={hnswLikeFigure} selectedStepId={selected} onClose={() => setSelected(null)} />
      </>
    }
    render(<Harness />)
    await userEvent.click(screen.getByRole('button', { name: '关闭' }))
    await waitFor(() => expect(screen.getByRole('button', { name: '图中步骤' })).toHaveFocus())
  })
})
