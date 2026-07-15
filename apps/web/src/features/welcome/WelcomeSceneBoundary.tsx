import {
  Component,
  lazy,
  Suspense,
  type ComponentType,
  type LazyExoticComponent,
  type ReactNode,
} from 'react'

import { WelcomeStaticBackdrop } from './WelcomeStaticBackdrop'

export interface WelcomeSceneRenderProps {
  chapterProgress?: number
}

export type WelcomeSceneComponent =
  | ComponentType<WelcomeSceneRenderProps>
  | LazyExoticComponent<ComponentType<WelcomeSceneRenderProps>>

interface WelcomeSceneBoundaryProps {
  Scene?: WelcomeSceneComponent
  activeChapter?: 0 | 1 | 2 | 3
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
  chapterProgress = 0,
  staticOnly = false,
}: WelcomeSceneBoundaryProps) {
  const fallback = <WelcomeStaticBackdrop activeChapter={activeChapter} />

  if (staticOnly) {
    return (
      <div className="mo-welcome-scene pointer-events-none z-0" aria-hidden="true">
        {fallback}
      </div>
    )
  }

  return (
    <div className="mo-welcome-scene pointer-events-none z-0" aria-hidden="true">
      <WelcomeSceneErrorBoundary fallback={fallback}>
        <Suspense fallback={fallback}>
          <Scene chapterProgress={chapterProgress} />
        </Suspense>
      </WelcomeSceneErrorBoundary>
    </div>
  )
}
