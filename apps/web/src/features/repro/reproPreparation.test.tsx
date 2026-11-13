import { act, fireEvent, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/test/renderWithProviders'
import { useReproPreparation, useReproPreparationPreview } from './reproPreparation'

function Preview() {
  const preview = useReproPreparationPreview()
  return <p>{preview?.display_name || '预览丢失'}</p>
}
function Navigation() {
  const [preparing, setPreparing] = useState(true)
  return <><button onClick={() => setPreparing(!preparing)}>切换视图</button>{preparing ? <Preview /> : <p>历史记录</p>}</>
}
afterEach(() => vi.useRealTimers())
it('retains the reviewed source binding when history stays open beyond query garbage collection', async () => {
  useReproPreparation.setState(useReproPreparation.getInitialState(), true)
  vi.useFakeTimers()
  const { queryClient } = renderWithProviders(<Navigation />)
  await act(async () => {
    queryClient.setQueryData(['repro', 'source-preview', 0], { preview_id: 'p1', manifest_hash: 'h1', display_name: '已审阅仓库', entries: [] })
    useReproPreparation.setState({ confirmed: true, step: 3 })
    await vi.advanceTimersByTimeAsync(1)
  })
  expect(screen.getByText('已审阅仓库')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '切换视图' }))
  await act(async () => { await vi.advanceTimersByTimeAsync(6 * 60 * 1000) })
  fireEvent.click(screen.getByRole('button', { name: '切换视图' }))
  expect(screen.getByText('已审阅仓库')).toBeInTheDocument()
  expect(useReproPreparation.getState()).toMatchObject({ confirmed: true, step: 3 })
  expect(queryClient.getQueryData(['repro', 'source-preview', 0])).toMatchObject({ preview_id: 'p1', manifest_hash: 'h1' })
})
