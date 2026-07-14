import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useRepoCards } from '@/api/repos'
import type { RepoCard } from '@/types'

import { RepoDetailDrawer } from './RepoDetailDrawer'

vi.mock('@/api/repos', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/repos')>()
  return { ...actual, useRepoCards: vi.fn() }
})

const repo: RepoCard = {
  id: 'repo-1',
  task_id: 'task-1',
  repo_url: 'https://github.com/example/research-kit',
  repo_name: 'example/research-kit',
  summary: 'A compact research implementation.',
  primary_language: 'Python',
  project_type: 'library',
  dependencies: ['numpy', 'pydantic'],
  entrypoints: ['src/main.py'],
  test_commands: ['pytest -q'],
  docs_paths: ['examples/basic.py'],
  license: 'MIT',
  risks: ['Benchmark coverage is limited.'],
  evidence_ids: ['ev-1'],
  field_labels: { summary: 'fact', risks: 'inference' },
}

describe('RepoDetailDrawer', () => {
  beforeEach(() => {
    vi.mocked(useRepoCards).mockReturnValue({
      data: [repo],
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never)
  })

  it('shows RepoCard summary, dependencies, entrypoints, tests, risks, and evidence links', () => {
    render(
      <MemoryRouter>
        <RepoDetailDrawer taskId="task-1" repoId="repo-1" open onClose={vi.fn()} />
      </MemoryRouter>,
    )

    expect(screen.getByRole('dialog', { name: 'example/research-kit' })).toBeInTheDocument()
    expect(screen.getByText('A compact research implementation.')).toBeInTheDocument()
    expect(screen.getByText('numpy')).toBeInTheDocument()
    expect(screen.getByText('src/main.py')).toBeInTheDocument()
    expect(screen.getByText('pytest -q')).toBeInTheDocument()
    expect(screen.getByText('examples/basic.py')).toBeInTheDocument()
    expect(screen.getByText('Benchmark coverage is limited.')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'ev-1' })).toHaveAttribute(
      'href',
      '/tasks/task-1/evidence?evidence=ev-1',
    )
  })

  it('keeps missing analysis fields visibly pending', () => {
    vi.mocked(useRepoCards).mockReturnValue({
      data: [{ ...repo, dependencies: [], entrypoints: [], test_commands: [], docs_paths: [], risks: [] }],
      isLoading: false,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never)

    render(
      <MemoryRouter>
        <RepoDetailDrawer taskId="task-1" repoId="repo-1" open onClose={vi.fn()} />
      </MemoryRouter>,
    )

    expect(screen.getAllByText('待补充').length).toBeGreaterThanOrEqual(4)
  })
})
