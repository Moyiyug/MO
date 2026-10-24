import { fireEvent, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'

import type { MapNode } from '@/types/proposal'

import { KnowledgeMap } from './KnowledgeMap'

vi.mock('@xyflow/react', () => ({
  ReactFlowProvider: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  ReactFlow: ({ children }: { children?: ReactNode }) => <div>{children}</div>,
  Background: () => null,
  Controls: () => null,
  MiniMap: () => <div data-testid="km-minimap" />,
  Handle: () => null,
  Position: { Left: 'left', Right: 'right', Top: 'top', Bottom: 'bottom' },
  MarkerType: { ArrowClosed: 'arrowclosed' },
  useReactFlow: () => ({ fitView: () => {} }),
}))

const node = (id: string): MapNode => ({
  id,
  label: id,
  summary: '',
  prereqs: [],
  status: 'untested',
  attempts: 0,
  last_answer: null,
  question: { stem: `${id}?`, options: ['甲', '乙'] },
})

function renderMap(count: number) {
  render(
    <KnowledgeMap
      nodes={Array.from({ length: count }, (_, i) => node(`n${i + 1}`))}
      onAnswer={vi.fn(async () => undefined)}
      onAskAgent={vi.fn()}
    />,
  )
}

describe('KnowledgeMap minimap', () => {
  it('hides minimap by default and shows labeled toggle when nodes > 3', () => {
    // Breaks if MiniMap stays mounted, the toggle is missing, or open does not reveal the map and title.
    renderMap(4)
    expect(screen.queryByTestId('km-minimap')).toBeNull()
    expect(screen.getByRole('button', { name: '小地图' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '小地图' }))
    expect(screen.getByTestId('km-minimap')).toBeTruthy()
    expect(screen.getByText('小地图')).toBeTruthy()
    expect(screen.getByRole('button', { name: '关闭小地图' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '关闭小地图' }))
    expect(screen.queryByTestId('km-minimap')).toBeNull()
    expect(screen.getByRole('button', { name: '小地图' })).toBeTruthy()
  })

  it('hides toggle when nodes <= 3', () => {
    // Breaks if the toggle (or a resident minimap) appears at the 3-node boundary or below.
    renderMap(2)
    expect(screen.queryByRole('button', { name: '小地图' })).toBeNull()
    expect(screen.queryByTestId('km-minimap')).toBeNull()
    renderMap(3)
    expect(screen.queryByRole('button', { name: '小地图' })).toBeNull()
    expect(screen.queryByTestId('km-minimap')).toBeNull()
  })
})
