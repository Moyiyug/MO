import { lazy, type ComponentType } from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { WelcomeView } from './WelcomeView'
import {
  WelcomeSceneBoundary,
  type WelcomeSceneComponent,
} from './WelcomeSceneBoundary'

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

  it('keeps the closing section outside the sticky chapter stage', () => {
    const PendingScene = lazy(
      () => new Promise<{ default: ComponentType }>(() => undefined),
    )
    const { container } = renderWelcome(PendingScene)
    const root = container.querySelector('.mo-welcome')
    const stage = container.querySelector('.mo-welcome-stage')
    const closing = container.querySelector('.mo-welcome-final')

    expect(root).not.toHaveClass('overflow-x-clip')
    expect(stage?.querySelector('.mo-welcome-scene')).not.toBeNull()
    expect(stage?.querySelector('.mo-welcome-chapters')).not.toBeNull()
    expect(stage?.contains(closing)).toBe(false)
    expect(closing).toHaveTextContent('探索可以开放，执行必须有边界。')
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

  it('in static-only mode skips a custom scene but still shows the static blueprint layer', async () => {
    const Scene = vi.fn(() => <div data-testid="unexpected-scene" />)

    render(<WelcomeSceneBoundary Scene={Scene} staticOnly activeChapter={2} />)

    expect(Scene).not.toHaveBeenCalled()
    expect(screen.queryByTestId('unexpected-scene')).not.toBeInTheDocument()
    expect(screen.getAllByTestId('welcome-artwork-stage')).toHaveLength(1)
    expect(screen.getByTestId('welcome-artwork-stage')).toHaveAttribute('data-reduced-motion', 'true')
    const blueprint = await screen.findByTestId('welcome-blueprint')
    expect(blueprint).toHaveAttribute('data-reduced-motion', 'true')
    expect(blueprint.querySelector('.mo-bp-scan')).toBeNull()
    expect(
      blueprint.querySelectorAll('.mo-bp-card[data-active="true"]'),
    ).toHaveLength(1)
  })

  it('renders the grain canvas and no raster artwork', () => {
    const PendingScene = lazy(
      () => new Promise<{ default: ComponentType }>(() => undefined),
    )
    const { container } = renderWelcome(PendingScene)
    const stage = screen.getByTestId('welcome-artwork-stage')
    expect(stage).toHaveClass('mo-grain')
    expect(container.querySelectorAll('img')).toHaveLength(0)
  })
})
