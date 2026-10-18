import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, useSearchParams } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { BasisView } from './BasisView'

vi.mock('@/features/evidence/EvidenceView', () => ({
  EvidenceView: () => <p>EVIDENCE</p>,
}))

vi.mock('@/features/comparison/ComparisonView', () => ({
  ComparisonView: () => <p>COMPARISON</p>,
}))

vi.mock('@/features/research-artifacts/ResearchArtifactsView', () => ({
  ResearchArtifactsView: () => <p>ARTIFACTS</p>,
}))

function SearchProbe() {
  const [params] = useSearchParams()
  return <output data-testid="search">{params.toString()}</output>
}

function renderBasis(entry: string) {
  render(
    <MemoryRouter initialEntries={[entry]}>
      <BasisView taskId="task-1" />
      <SearchProbe />
    </MemoryRouter>,
  )
}

describe('BasisView', () => {
  it('shows evidence by default', () => {
    renderBasis('/tasks/task-1/basis')
    expect(screen.getByText('EVIDENCE')).toBeInTheDocument()
    expect(screen.queryByText('COMPARISON')).not.toBeInTheDocument()
    expect(screen.queryByText('ARTIFACTS')).not.toBeInTheDocument()
  })

  it('shows comparison when the tab query asks for it', () => {
    renderBasis('/tasks/task-1/basis?tab=comparison')
    expect(screen.getByText('COMPARISON')).toBeInTheDocument()
    expect(screen.queryByText('EVIDENCE')).not.toBeInTheDocument()
  })

  it('falls back to evidence for an unknown tab', () => {
    renderBasis('/tasks/task-1/basis?tab=nope')
    expect(screen.getByText('EVIDENCE')).toBeInTheDocument()
    expect(screen.queryByText('COMPARISON')).not.toBeInTheDocument()
  })

  it('keeps existing query keys when a tab is selected', async () => {
    renderBasis('/tasks/task-1/basis?claim=c1')
    await userEvent.click(screen.getByRole('tab', { name: '科研产物' }))
    const search = screen.getByTestId('search').textContent ?? ''
    expect(search).toContain('tab=artifacts')
    expect(search).toContain('claim=c1')
    expect(screen.getByText('ARTIFACTS')).toBeInTheDocument()
  })
})
