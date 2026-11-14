import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { WelcomeChapters } from './WelcomeChapters'

// JSDOM has no viewport observer; visibility and motion are checked in the browser.
vi.mock('motion/react', async (importOriginal) => ({
  ...await importOriginal<typeof import('motion/react')>(),
  useInView: () => true,
}))

describe('WelcomeChapters', () => {
  it('renders four semantic chapters and marks the active one without Canvas', () => {
    const { container } = render(
      <MemoryRouter>
        <WelcomeChapters activeChapter={2} />
      </MemoryRouter>,
    )

    expect(screen.getByRole('heading', { name: '定义问题' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '追溯证据' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '受控执行' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '版本化结论' })).toBeInTheDocument()
    expect(container.querySelectorAll('[data-welcome-chapter]')).toHaveLength(4)
    expect(
      screen.getByRole('heading', { name: '受控执行' }).closest('section'),
    ).toHaveAttribute('aria-current', 'step')
    expect(
      screen.getByRole('heading', { name: '定义问题' }).closest('section'),
    ).not.toHaveAttribute('aria-current')
  })

  it('keeps supporting coordinates secondary and final links canonical', () => {
    render(
      <MemoryRouter>
        <WelcomeChapters activeChapter={0} />
      </MemoryRouter>,
    )

    expect(screen.getByText('PROBLEM / BOUNDARY')).toHaveClass('hidden', 'sm:block')
    expect(screen.getByRole('link', { name: '打开 Agent 工作台' })).toHaveAttribute(
      'href',
      '/agent/new',
    )
    expect(screen.getByRole('link', { name: '创建固定研究任务' })).toHaveAttribute(
      'href',
      '/tasks/new',
    )
  })
})
