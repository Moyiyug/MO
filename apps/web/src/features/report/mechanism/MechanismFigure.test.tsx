import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'

import type { MechanismFigure as MechanismFigureModel } from '@/types'
import { hnswLikeFigure } from '@/test/fixtures/mechanismFigure'

import chapterSource from './MechanismChapter.tsx?raw'
import figureSource from './MechanismFigure.tsx?raw'
import tokenSource from './figureTokens.ts?raw'
import { MechanismFigure } from './MechanismFigure'
import { ACCENT, DASH, FONT, INK, STROKE } from './figureTokens'

function Harness({ figure, onSelect }: { figure: MechanismFigureModel; onSelect?: (stepId: string | null) => void }) {
  const [selectedStepId, setSelectedStepId] = useState<string | null>(null)
  return <MechanismFigure figure={figure} selectedStepId={selectedStepId} onSelect={(stepId) => { onSelect?.(stepId); setSelectedStepId(stepId) }} />
}

describe('MechanismFigure', () => {
  it('copies the paper figure tokens', () => {
    expect(INK).toBe('#1f2933')
    expect(ACCENT).toBe('#2f5d8a')
    expect(STROKE).toBe(1.25)
    expect(DASH).toBe('4 3')
    expect(FONT).toContain('Noto Sans SC')
  })

  it('draws the hnsw_like steps in golden order with one difference row', () => {
    // apps/api/mo_api/tests/fixtures/mechanism/figures/hnsw_like.svg
    const { container } = render(<MechanismFigure figure={hnswLikeFigure} selectedStepId={null} onSelect={vi.fn()} />)

    const steps = [...container.querySelectorAll('.mo-fig-step')]
    expect(steps).toHaveLength(5)
    expect(steps.map((step) => step.getAttribute('data-step-id'))).toEqual(['h1', 'a1', 'h2', 'h3', 'a3'])
    expect(container.querySelectorAll('.mo-fig-row[data-diff=true]')).toHaveLength(1)
    expect(container.querySelector('.mo-fig-empty')).toHaveTextContent('无对应步骤')
    expect(container.innerHTML).not.toContain('BACKEND_SVG_MUST_NOT_BE_INJECTED')
  })

  it('places the caption under the svg', () => {
    const { container } = render(<MechanismFigure figure={hnswLikeFigure} selectedStepId={null} onSelect={vi.fn()} />)

    const svg = container.querySelector('svg')
    const caption = container.querySelector('figcaption')
    expect(caption?.textContent).toBe('图 4-1\u3000hnswlib 与 Annoy：查询流程')
    expect(svg?.compareDocumentPosition(caption as Node)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
  })

  it('selects a step from click, Enter, and Space, then clears it', async () => {
    const user = userEvent.setup()
    const onSelect = vi.fn()
    render(<Harness figure={hnswLikeFigure} onSelect={onSelect} />)
    const step = screen.getByRole('button', { name: '第 1 步：选择入口层（已确认）' })

    await user.click(step)
    expect(onSelect).toHaveBeenLastCalledWith('h1')
    expect(step).toHaveAttribute('aria-expanded', 'true')
    expect(step).toHaveAttribute('aria-controls', 'mech-detail-fig-4-1')

    await user.click(step)
    expect(onSelect).toHaveBeenLastCalledWith(null)
    expect(step).toHaveAttribute('aria-expanded', 'false')

    step.focus()
    await user.keyboard('{Enter}')
    expect(onSelect).toHaveBeenLastCalledWith('h1')
    expect(step).toHaveAttribute('aria-expanded', 'true')
    await user.keyboard('{Enter}')
    expect(onSelect).toHaveBeenLastCalledWith(null)

    await user.keyboard(' ')
    expect(onSelect).toHaveBeenLastCalledWith('h1')
    await user.keyboard(' ')
    expect(onSelect).toHaveBeenLastCalledWith(null)
    expect(step).toHaveAttribute('aria-expanded', 'false')
  })

  it('names an unconfirmed step in the accessible label', () => {
    const figure: MechanismFigureModel = {
      ...hnswLikeFigure,
      layout: {
        ...hnswLikeFigure.layout,
        rows: hnswLikeFigure.layout.rows.map((row, index) => index === 0 ? {
          ...row,
          cells: row.cells.map((cell, cellIndex) => cell && cellIndex === 0 ? { ...cell, status: 'unconfirmed' } : cell),
        } : row),
      },
    }
    render(<MechanismFigure figure={figure} selectedStepId={null} onSelect={vi.fn()} />)
    expect(screen.getByRole('button', { name: /未确认/ })).toHaveAttribute('aria-label', '第 1 步：选择入口层（未确认）')
  })

  it('does not import a flow canvas or inject svg html', () => {
    const source = `${figureSource}\n${chapterSource}\n${tokenSource}`
    expect(source).not.toContain('@xyflow/react')
    expect(figureSource).not.toContain('dangerouslySetInnerHTML')
    expect(figureSource).not.toContain('mermaid')
  })
})

describe('MechanismFigure label hygiene', () => {
  it('does not repeat 未确认 in the accessible name and keeps a lone close paren with its text', async () => {
    const { render } = await import('@testing-library/react')
    const { MechanismFigure } = await import('./MechanismFigure')
    const { hnswLikeFigure } = await import('@/test/fixtures/mechanismFigure')
    const rows = hnswLikeFigure.layout.rows.map((row, index) => index === 0 ? {
      ...row,
      cells: row.cells.map((cell, ci) => cell && ci === 0 ? { ...cell, status: 'unconfirmed' as const, lines: ['选择入口层（未确认', '）'] } : cell),
    } : row)
    const { container } = render(<MechanismFigure figure={{ ...hnswLikeFigure, layout: { ...hnswLikeFigure.layout, rows } }} selectedStepId={null} onSelect={() => {}} />)
    const step = container.querySelector('[data-status="unconfirmed"]')
    expect(step?.getAttribute('aria-label')).toBe('第 1 步：选择入口层（未确认）')
    expect(step?.querySelectorAll('tspan').length).toBe(1)
    expect(container.querySelector('.mo-fig-empty-line')).toBeNull()
  })
})
