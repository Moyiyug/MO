import type { ReactNode } from 'react'
import { render, screen } from '@testing-library/react'
import { useReducedMotion } from 'motion/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import WelcomeScene from './WelcomeScene'

vi.mock('motion/react', () => ({
  useReducedMotion: vi.fn(),
}))

vi.mock('@react-three/fiber', () => ({
  Canvas: ({
    children,
    frameloop,
  }: {
    children: ReactNode
    frameloop: string
  }) => (
    <div
      data-testid="lifecycle-canvas"
      data-frameloop={frameloop}
      aria-hidden="true"
    >
      {children}
    </div>
  ),
}))

vi.mock('@react-three/drei', () => ({
  PerformanceMonitor: () => null,
}))

vi.mock('./ResearchGrid', () => ({ ResearchGrid: () => null }))
vi.mock('./ProblemField', () => ({ ProblemField: () => null }))
vi.mock('./EvidenceTrace', () => ({ EvidenceTrace: () => null }))
vi.mock('./ControlledExecution', () => ({ ControlledExecution: () => null }))
vi.mock('./VersionedConclusion', () => ({ VersionedConclusion: () => null }))
vi.mock('./ScenePrimitives', () => ({
  SceneParticles: ({ opacity }: { opacity: number }) => (
    <span data-testid="scene-particles" data-opacity={opacity} />
  ),
}))
vi.mock('./WelcomeCameraRig', () => ({
  WelcomeCameraRig: ({
    chapterProgress,
    reducedMotion,
  }: {
    chapterProgress: number
    reducedMotion: boolean
  }) => (
    <span
      data-testid="lifecycle-camera"
      data-progress={chapterProgress}
      data-reduced-motion={reducedMotion}
    />
  ),
}))

function setVisibility(value: DocumentVisibilityState) {
  Object.defineProperty(document, 'visibilityState', {
    configurable: true,
    value,
  })
}

describe('WelcomeScene lifecycle', () => {
  beforeEach(() => {
    setVisibility('visible')
    vi.mocked(useReducedMotion).mockReturnValue(false)
    vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1))
  })

  afterEach(() => {
    vi.restoreAllMocks()
    vi.unstubAllGlobals()
  })

  it('selects frameloop never when the document starts hidden', () => {
    setVisibility('hidden')

    render(<WelcomeScene />)

    expect(screen.getByTestId('lifecycle-canvas')).toHaveAttribute(
      'data-frameloop',
      'never',
    )
  })

  it('keeps the Canvas transparent for the DOM artwork stage', () => {
    const { container } = render(<WelcomeScene />)

    expect(container.querySelector('color[attach="background"]')).toBeNull()
  })

  it('keeps structural particles visible during normal motion', () => {
    render(<WelcomeScene />)

    expect(screen.getByTestId('scene-particles')).toHaveAttribute(
      'data-opacity',
      '0.32',
    )
  })

  it('uses a static camera pose and no particles under reduced motion', () => {
    vi.mocked(useReducedMotion).mockReturnValue(true)

    render(<WelcomeScene chapterProgress={0.74} />)

    expect(screen.getByTestId('lifecycle-camera')).toHaveAttribute(
      'data-reduced-motion',
      'true',
    )
    expect(screen.getByTestId('lifecycle-camera')).toHaveAttribute(
      'data-progress',
      '0.74',
    )
    expect(screen.getByTestId('scene-particles')).toHaveAttribute(
      'data-opacity',
      '0',
    )
  })

  it('unmounts Canvas, removes listeners, and owns no residual animation frame', () => {
    const addDocumentListener = vi.spyOn(document, 'addEventListener')
    const removeDocumentListener = vi.spyOn(document, 'removeEventListener')
    const addWindowListener = vi.spyOn(window, 'addEventListener')
    const removeWindowListener = vi.spyOn(window, 'removeEventListener')

    const { unmount } = render(<WelcomeScene />)
    const visibilityRegistration = addDocumentListener.mock.calls.find(
      ([event]) => event === 'visibilitychange',
    )
    const resizeRegistration = addWindowListener.mock.calls.find(
      ([event]) => event === 'resize',
    )
    expect(visibilityRegistration).toBeDefined()
    expect(resizeRegistration).toBeDefined()

    unmount()

    expect(screen.queryByTestId('lifecycle-canvas')).not.toBeInTheDocument()
    expect(removeDocumentListener).toHaveBeenCalledWith(
      'visibilitychange',
      visibilityRegistration?.[1],
    )
    expect(removeWindowListener).toHaveBeenCalledWith(
      'resize',
      resizeRegistration?.[1],
    )
    expect(window.requestAnimationFrame).not.toHaveBeenCalled()
  })
})
