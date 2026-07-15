import { lazy, type ComponentType } from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { WelcomeView } from './WelcomeView'
import {
  WelcomeSceneBoundary,
  type WelcomeSceneComponent,
} from './WelcomeSceneBoundary'
import type { WelcomeArtwork } from './welcomeArtwork'

const artwork: WelcomeArtwork = {
  chapters: [
    '/problem.webp',
    '/evidence.webp',
    '/control.webp',
    '/version.webp',
  ],
  paperGrain: '/grain.webp',
  fragmentMask: '/mask.webp',
}

function renderWelcome(Scene: WelcomeSceneComponent) {
  return render(
    <MemoryRouter>
      <WelcomeView Scene={Scene} />
    </MemoryRouter>,
  )
}

function expectDomNarrative() {
  expect(screen.getByRole('heading', { level: 1, name: 'MO' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: '开始 Agent 对话' })).toHaveAttribute(
    'href',
    '/agent/new',
  )
  expect(screen.getByRole('link', { name: '新建研究任务' })).toHaveAttribute(
    'href',
    '/tasks/new',
  )
  expect(screen.getByRole('link', { name: '下一章：定义问题' })).toHaveAttribute(
    'href',
    '#welcome-problem-title',
  )
  expect(screen.getAllByTestId('welcome-artwork-stage')).toHaveLength(1)
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('WelcomeSceneBoundary', () => {
  it('keeps the DOM narrative while the lazy scene is pending', () => {
    const PendingScene = lazy(
      () => new Promise<{ default: ComponentType }>(() => undefined),
    )

    const { container } = renderWelcome(PendingScene)

    expectDomNarrative()
    expect(screen.getByTestId('welcome-static-backdrop')).toHaveAttribute(
      'aria-hidden',
      'true',
    )
    expect(container.querySelector('canvas')).toBeNull()
  })

  it('replaces the loading fallback when the lazy scene resolves', async () => {
    const ResolvedScene = lazy(async () => ({
      default: () => <div data-testid="welcome-webgl-scene" aria-hidden="true" />,
    }))

    renderWelcome(ResolvedScene)

    expectDomNarrative()
    expect(await screen.findByTestId('welcome-webgl-scene')).toBeInTheDocument()
  })

  it('catches a rejected scene and preserves the accessible DOM fallback', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const RejectedScene = lazy(() =>
      Promise.reject(new Error('synthetic WebGL failure')),
    )

    const { container } = renderWelcome(RejectedScene)

    await waitFor(() => {
      expect(screen.getByTestId('welcome-static-backdrop')).toBeInTheDocument()
    })
    expectDomNarrative()
    expect(screen.getByTestId('welcome-static-backdrop')).toHaveAttribute(
      'aria-hidden',
      'true',
    )
    expect(container.querySelector('canvas')).toBeNull()
    expect(screen.queryByText(/synthetic WebGL failure/i)).not.toBeInTheDocument()
  })

  it('renders four semantic chapters independently of the scene', () => {
    const PendingScene = lazy(
      () => new Promise<{ default: ComponentType }>(() => undefined),
    )

    renderWelcome(PendingScene)

    expect(screen.getByRole('heading', { name: '定义问题' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '追溯证据' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '受控执行' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: '版本化结论' })).toBeInTheDocument()
  })

  it('skips the lazy scene entirely in static-only mode', () => {
    const Scene = vi.fn(() => <div data-testid="unexpected-scene" />)

    render(
      <WelcomeSceneBoundary
        Scene={Scene}
        artwork={artwork}
        staticOnly
        activeChapter={2}
      />,
    )

    expect(Scene).not.toHaveBeenCalled()
    expect(screen.getByTestId('welcome-static-backdrop')).toBeInTheDocument()
    expect(screen.getAllByTestId('welcome-artwork-stage')).toHaveLength(1)
    expect(
      screen
        .getAllByTestId('welcome-artwork-plate')
        .find((image) => image.getAttribute('data-active') === 'true'),
    ).toHaveAttribute('src', '/control.webp')
    expect(screen.queryByTestId('unexpected-scene')).not.toBeInTheDocument()
  })
})
