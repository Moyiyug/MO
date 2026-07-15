import { type ReactNode } from 'react'
import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useWelcomeRuntimePolicy } from '../hooks/useWelcomeRuntimePolicy'
import WelcomeScene from './WelcomeScene'

vi.mock('@react-three/fiber', () => ({
  Canvas: ({
    children,
    dpr,
    frameloop,
  }: {
    children: ReactNode
    dpr: number
    frameloop: string
  }) => (
    <div
      data-testid="welcome-canvas"
      data-dpr={dpr}
      data-frameloop={frameloop}
      aria-hidden="true"
    >
      {children}
    </div>
  ),
}))

vi.mock('@react-three/drei', () => ({
  PerformanceMonitor: ({
    onChange,
  }: {
    onChange: (event: { factor: number }) => void
  }) => (
    <button
      type="button"
      data-testid="performance-monitor"
      onClick={() => onChange({ factor: 0.4 })}
    />
  ),
}))

vi.mock('../hooks/useWelcomeRuntimePolicy', () => ({
  useWelcomeRuntimePolicy: vi.fn(),
}))

vi.mock('./WelcomeCameraRig', () => ({
  WelcomeCameraRig: ({
    chapterProgress,
    reducedMotion,
  }: {
    chapterProgress: number
    reducedMotion: boolean
  }) => (
    <div
      data-testid="camera-rig"
      data-progress={chapterProgress}
      data-reduced-motion={reducedMotion}
    />
  ),
}))

vi.mock('./ResearchGrid', () => ({
  ResearchGrid: () => <div data-testid="ResearchGrid" />,
}))

vi.mock('./ProblemField', () => ({
  ProblemField: () => <div data-testid="ProblemField" />,
}))

vi.mock('./EvidenceTrace', () => ({
  EvidenceTrace: () => <div data-testid="EvidenceTrace" />,
}))

vi.mock('./ControlledExecution', () => ({
  ControlledExecution: () => <div data-testid="ControlledExecution" />,
}))

vi.mock('./VersionedConclusion', () => ({
  VersionedConclusion: () => <div data-testid="VersionedConclusion" />,
}))

const animatedPolicy = {
  visible: true,
  reducedMotion: false,
  quality: {
    dpr: 1.5,
    particles: 360,
    depthLayers: 3,
    postprocessing: true,
  },
}

describe('WelcomeScene', () => {
  beforeEach(() => {
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      value: 768,
    })
    Object.defineProperty(window, 'devicePixelRatio', {
      configurable: true,
      value: 2,
    })
    vi.mocked(useWelcomeRuntimePolicy).mockReturnValue(animatedPolicy)
  })

  it('uses bounded DPR and an active frame loop only while visible', () => {
    render(<WelcomeScene chapterProgress={0.5} />)

    expect(screen.getByTestId('welcome-canvas')).toHaveAttribute(
      'data-frameloop',
      'always',
    )
    expect(screen.getByTestId('welcome-canvas')).toHaveAttribute(
      'data-dpr',
      '1.5',
    )
    expect(screen.getByTestId('camera-rig')).toHaveAttribute(
      'data-progress',
      '0.5',
    )
    expect(screen.getByTestId('ProblemField')).toBeInTheDocument()
    expect(screen.getByTestId('VersionedConclusion')).toBeInTheDocument()
  })

  it('stops rendering when the document is hidden', () => {
    vi.mocked(useWelcomeRuntimePolicy).mockReturnValue({
      ...animatedPolicy,
      visible: false,
    })

    render(<WelcomeScene />)

    expect(screen.getByTestId('welcome-canvas')).toHaveAttribute(
      'data-frameloop',
      'never',
    )
  })

  it('passes reduced-motion state to the camera rig', () => {
    vi.mocked(useWelcomeRuntimePolicy).mockReturnValue({
      visible: true,
      reducedMotion: true,
      quality: {
        dpr: 1,
        particles: 0,
        depthLayers: 1,
        postprocessing: false,
      },
    })

    render(<WelcomeScene chapterProgress={0.75} />)

    expect(screen.getByTestId('camera-rig')).toHaveAttribute(
      'data-reduced-motion',
      'true',
    )
  })

  it('feeds Drei performance changes back into the runtime policy', () => {
    render(<WelcomeScene />)

    act(() => {
      fireEvent.click(screen.getByTestId('performance-monitor'))
    })

    expect(useWelcomeRuntimePolicy).toHaveBeenLastCalledWith({
      width: 768,
      dpr: 2,
      performanceFactor: 0.4,
    })
  })
})
