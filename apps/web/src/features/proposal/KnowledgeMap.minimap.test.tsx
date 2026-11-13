import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'

import type { CheckpointResult, MapNode } from '@/types/proposal'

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

it('keeps a late result with its submitted concept while the list remains usable', async () => {
  let confirm: (receipt: CheckpointResult) => void = () => { throw new Error('answer was not submitted') }
  const onAnswer = vi.fn(() => new Promise<CheckpointResult>(resolve => { confirm = resolve }))
  render(<KnowledgeMap nodes={[node('甲概念'), node('乙概念')]} defaultView="list" onAnswer={onAnswer} onAskAgent={vi.fn()} />)
  const list = screen.getByRole('list', { name: '概念列表' })
  fireEvent.click(screen.getByRole('radio', { name: '甲' }))
  fireEvent.click(screen.getByRole('button', { name: '提交' }))
  fireEvent.click(within(list).getByRole('button', { name: /乙概念/ }))
  confirm({ node_id: '甲概念', correct: true, status: 'mastered', answer_index: 0, explain: '甲的解析', your_answer: '甲', correct_answer: '甲' })
  await waitFor(() => expect(screen.getByRole('button', { name: '不知道' })).toBeEnabled())
  expect(screen.queryByText('甲的解析')).not.toBeInTheDocument()
  fireEvent.click(within(list).getByRole('button', { name: /甲概念/ }))
  expect(screen.getByText('甲的解析')).toBeInTheDocument()
  expect(onAnswer).toHaveBeenCalledExactlyOnceWith('甲概念', 0)
})
