import {
  Component,
  lazy,
  Suspense,
  type ComponentType,
  type LazyExoticComponent,
  type ReactNode,
} from 'react'

import { WelcomeArtworkStage } from './WelcomeArtworkStage'
import { WelcomeStaticBackdrop } from './WelcomeStaticBackdrop'
import type { WelcomeArtwork } from './welcomeArtwork'

export interface WelcomeSceneRenderProps {
  chapterProgress?: number
}

export type WelcomeSceneComponent =
  | ComponentType<WelcomeSceneRenderProps>
  | LazyExoticComponent<ComponentType<WelcomeSceneRenderProps>>

interface WelcomeSceneBoundaryProps {
  Scene?: WelcomeSceneComponent
  activeChapter?: 0 | 1 | 2 | 3
  artwork?: WelcomeArtwork
  chapterProgress?: number
  staticOnly?: boolean
}

interface WelcomeSceneErrorBoundaryProps {
  children: ReactNode
  fallback: ReactNode
}

interface WelcomeSceneErrorBoundaryState {
  failed: boolean
}

class WelcomeSceneErrorBoundary extends Component<
  WelcomeSceneErrorBoundaryProps,
  WelcomeSceneErrorBoundaryState
> {
  state: WelcomeSceneErrorBoundaryState = { failed: false }

  static getDerivedStateFromError(): WelcomeSceneErrorBoundaryState {
    return { failed: true }
  }

  render() {
    return this.state.failed ? this.props.fallback : this.props.children
  }
}

const DefaultWelcomeScene = lazy(() => import('./scene/WelcomeScene'))

export function WelcomeSceneBoundary({
  Scene = DefaultWelcomeScene,
  activeChapter = 0,
  artwork,
  chapterProgress = 0,
  staticOnly = false,
}: WelcomeSceneBoundaryProps) {
  const fallback = <WelcomeStaticBackdrop />

  if (staticOnly) {
    return (
      <div className="mo-welcome-scene pointer-events-none z-0" aria-hidden="true">
        <WelcomeArtworkStage
          activeChapter={activeChapter}
          artwork={artwork}
          chapterProgress={chapterProgress}
          reducedMotion
        />
        {fallback}
      </div>
    )
  }

  return (
    <div className="mo-welcome-scene pointer-events-none z-0" aria-hidden="true">
      <WelcomeArtworkStage
        activeChapter={activeChapter}
        artwork={artwork}
        chapterProgress={chapterProgress}
        reducedMotion={false}
      />
      <WelcomeSceneErrorBoundary fallback={fallback}>
        <Suspense fallback={fallback}>
          <Scene chapterProgress={chapterProgress} />
        </Suspense>
      </WelcomeSceneErrorBoundary>
    </div>
  )
}
