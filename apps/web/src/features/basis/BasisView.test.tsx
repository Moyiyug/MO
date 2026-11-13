import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes, useSearchParams } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { GlobalShell } from '@/app/layouts/GlobalShell'

import { BasisView } from './BasisView'

vi.mock('@/features/evidence/EvidenceView', () => ({
  EvidenceView: () => <><p>EVIDENCE</p><input aria-label="证据筛选草稿" /></>,
}))

vi.mock('@/features/comparison/ComparisonView', () => ({
  ComparisonView: () => <><p>COMPARISON</p><input aria-label="权重草稿" /></>,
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
      <Routes><Route element={<GlobalShell />}><Route path="/tasks/:taskId/basis" element={<BasisView taskId="task-1" />} /></Route></Routes>
      <SearchProbe />
    </MemoryRouter>,
  )
}

describe('BasisView', () => {
  it('retains visited panel drafts through query tab navigation in the real shell', async () => {
    renderBasis('/tasks/task-1/basis?reportVersion=1')
    const evidenceInput = screen.getByRole('textbox', { name: '证据筛选草稿' })
    await userEvent.type(evidenceInput, '保留的检索')
    await userEvent.click(screen.getByRole('link', { name: '对比' }))
    await userEvent.type(screen.getByRole('textbox', { name: '权重草稿' }), '0.35')
    expect(evidenceInput).toBeInTheDocument()
    expect(evidenceInput).not.toBeVisible()
    await userEvent.click(screen.getByRole('link', { name: '证据' }))
    expect(screen.getByRole('textbox', { name: '证据筛选草稿' })).toBe(evidenceInput)
    expect(evidenceInput).toHaveValue('保留的检索')
    await userEvent.click(screen.getByRole('link', { name: '对比' }))
    expect(screen.getByRole('textbox', { name: '权重草稿' })).toHaveValue('0.35')
    expect(screen.getByTestId('search')).toHaveTextContent('reportVersion=1')
  })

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
    await userEvent.click(screen.getByRole('link', { name: '科研产物' }))
    const search = screen.getByTestId('search').textContent ?? ''
    expect(search).toContain('tab=artifacts')
    expect(search).toContain('claim=c1')
    expect(screen.getByText('ARTIFACTS')).toBeInTheDocument()
  })
})
